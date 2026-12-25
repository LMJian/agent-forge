// Read-only Go syntax extraction. Uses only the standard library; never loads modules.
package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/printer"
	"go/token"
	"os"
	pathpkg "path"
	"regexp"
	"sort"
	"strconv"
	"strings"
)

type input struct {
	Files map[string]string `json:"files"`
}
type entry struct {
	Kind   string `json:"kind"`
	Symbol string `json:"symbol"`
	Value  string `json:"value"`
}
type result struct {
	Entries []entry          `json:"entries"`
	Error   string           `json:"error,omitempty"`
	Review  []reviewFunction `json:"review,omitempty"`
}
type reviewFunction struct {
	Symbol string   `json:"symbol"`
	Value  string   `json:"value"`
	Risks  []string `json:"risks"`
}

var important = regexp.MustCompile(`(?i)(auth|permission|access|retry|dedup|idempoten|restore|resume|revoke|withdraw|encrypt|decrypt|ttl|receipt)`)
var persistent = regexp.MustCompile(`(?i)(store|cache|redis|abase|database|repository|\bdb\b|\bkv\b)`)
var model = regexp.MustCompile(`(?i)(request|response|record|state|entity|model)$`)
var rpcReceiver = regexp.MustCompile(`(?i)(serviceimpl|handler|server)`)

// Receiver form affects the method set, but not the method's identity.
func receiverType(expr ast.Expr) (name string, pointer bool) {
	switch t := expr.(type) {
	case *ast.Ident:
		return t.Name, false
	case *ast.ParenExpr:
		return receiverType(t.X)
	case *ast.StarExpr:
		name, _ := receiverType(t.X)
		return name, true
	case *ast.IndexExpr:
		return receiverType(t.X)
	case *ast.IndexListExpr:
		return receiverType(t.X)
	default:
		return "", false
	}
}

func unwrap(expr ast.Expr) ast.Expr {
	for {
		p, ok := expr.(*ast.ParenExpr)
		if !ok {
			return expr
		}
		expr = p.X
	}
}

// Identify unambiguous local operations without type-checking the module.
// Unknown receivers (including application types with familiar method names)
// still go through the conservative route and persistence checks.
func localMethod(expr ast.Expr, method string, imports map[string]string) bool {
	var typ ast.Expr
	switch x := unwrap(expr).(type) {
	case *ast.Ident:
		if x.Obj == nil || x.Obj.Kind != ast.Var {
			return false
		}
		switch decl := x.Obj.Decl.(type) {
		case *ast.Field:
			typ = decl.Type
		case *ast.ValueSpec:
			typ = decl.Type
		}
	case *ast.CallExpr:
		if id, ok := x.Fun.(*ast.Ident); ok && id.Name == "new" && id.Obj == nil && len(x.Args) == 1 {
			typ = x.Args[0]
		}
	}
	if typ == nil {
		return false
	}
	typ = unwrap(typ)
	if ptr, ok := typ.(*ast.StarExpr); ok {
		typ = unwrap(ptr.X)
	}
	t, ok := typ.(*ast.SelectorExpr)
	if !ok {
		return false
	}
	pkg, ok := t.X.(*ast.Ident)
	if !ok || pkg.Obj != nil {
		return false
	}
	switch imports[pkg.Name] + "." + t.Sel.Name {
	case "net/http.Header", "net/url.Values":
		return method == "Get" || method == "Set" || method == "Del"
	case "sync.Map":
		return method == "Delete" || method == "CompareAndSwap"
	case "math/big.Int", "math/big.Rat", "math/big.Float":
		return method == "Set"
	}
	return false
}

func main() {
	var in input
	if err := json.NewDecoder(os.Stdin).Decode(&in); err != nil {
		panic(err)
	}
	out := map[string]result{}
	for path, source := range in.Files {
		set := token.NewFileSet()
		file, err := parser.ParseFile(set, path, source, 0)
		if err != nil {
			out[path] = result{Error: "Go syntax could not be parsed"}
			continue
		}
		imports := map[string]string{}
		for _, spec := range file.Imports {
			pkg, err := strconv.Unquote(spec.Path.Value)
			if err != nil {
				continue
			}
			alias := pathpkg.Base(pkg)
			if spec.Name != nil {
				alias = spec.Name.Name
			}
			imports[alias] = pkg
		}
		var entries []entry
		var functions []reviewFunction
		var extractionError string
		initCount := 0
		printNode := func(n ast.Node) string {
			var b bytes.Buffer
			if err := printer.Fprint(&b, set, n); err != nil {
				extractionError = fmt.Sprintf("Could not print Go contract node %T: %v", n, err)
				return ""
			}
			return b.String()
		}
		add := func(kind, symbol, value string) { entries = append(entries, entry{kind, symbol, value}) }
		for _, decl := range file.Decls {
			switch d := decl.(type) {
			case *ast.GenDecl:
				for _, spec := range d.Specs {
					switch s := spec.(type) {
					case *ast.TypeSpec:
						if st, ok := s.Type.(*ast.StructType); ok {
							for _, field := range st.Fields.List {
								if field.Tag == nil && !model.MatchString(s.Name.Name) {
									continue
								}
								names := []string{}
								for _, name := range field.Names {
									names = append(names, name.Name)
								}
								fieldType := printNode(field.Type)
								value := fieldType
								if field.Tag != nil {
									value += " " + field.Tag.Value
								}
								if len(names) == 0 {
									names = []string{"embedded:" + fieldType}
								}
								for _, name := range names {
									add("schema", s.Name.Name+"."+name, value)
								}
							}
						} else if _, ok := s.Type.(*ast.InterfaceType); ok {
							add("interface", s.Name.Name, printNode(s.Type))
						}
					case *ast.ValueSpec:
						for _, name := range s.Names {
							if important.MatchString(name.Name) || strings.Contains(strings.ToLower(name.Name), "key") {
								add("storage_or_flow", name.Name, printNode(s))
							}
						}
					}
				}
			case *ast.FuncDecl:
				name := d.Name.Name
				receiver := ""
				pointerReceiver := false
				if name == "init" && d.Recv == nil {
					// Go permits multiple package initializers in a single file.
					initCount++
					name = fmt.Sprintf("init#%d", initCount)
				}
				if d.Recv != nil {
					if len(d.Recv.List) == 1 {
						receiver, pointerReceiver = receiverType(d.Recv.List[0].Type)
					}
					if receiver == "" {
						extractionError = "Go method receiver could not be identified"
						continue
					}
					name = receiver + "." + name
				}
				signature := printNode(d.Type)
				if ast.IsExported(d.Name.Name) && (rpcReceiver.MatchString(receiver) ||
					(strings.Contains(signature, "context.Context") && (strings.Contains(signature, "Request") || strings.Contains(signature, "Response"))) ||
					strings.Contains(signature, "http.ResponseWriter") || strings.Contains(signature, "RequestContext")) {
					if pointerReceiver {
						signature = "pointer receiver " + signature
					}
					add("interface", name, signature)
				}
				if important.MatchString(name) || strings.HasSuffix(strings.ToLower(d.Name.Name), "key") {
					add("storage_or_flow", name, printNode(d))
				}
				calls := map[string][]string{}
				if d.Body == nil {
					continue
				}
				if important.MatchString(printNode(d.Body)) {
					add("flow_review", name+"/behavior", printNode(d.Body))
				}
				batch, dependency := false, false
				ast.Inspect(d.Body, func(n ast.Node) bool {
					switch n.(type) {
					case *ast.RangeStmt, *ast.ForStmt:
						batch = true
					}
					call, ok := n.(*ast.CallExpr)
					if !ok {
						return true
					}
					selector, ok := call.Fun.(*ast.SelectorExpr)
					if !ok {
						return true
					}
					method := selector.Sel.Name
					if localMethod(selector.X, method, imports) {
						return true
					}
					receiver := strings.ToLower(printNode(selector.X))
					if strings.Contains(receiver, "rpc") || strings.Contains(receiver, "client") ||
						strings.Contains(receiver, "remote") || strings.Contains(receiver, "proxy") ||
						strings.Contains(receiver, "access") || strings.Contains(receiver, "transport") ||
						strings.HasPrefix(method, "Query") ||
						(strings.HasPrefix(method, "Get") && strings.Contains(strings.ToLower(method), "access")) {
						dependency = true
					}
					kind := ""
					switch strings.ToUpper(method) {
					case "GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "ANY", "HANDLE", "HANDLEFUNC", "GROUP", "ROUTE", "METHODS":
						kind = "route"
					case "SET", "SETEX", "SETNX", "HSET", "HDEL", "DEL", "EXPIRE", "PEXPIRE", "CAS", "COMPAREANDSWAP", "INSERT", "UPDATE", "DELETEONE", "CREATEINDEX", "AUTOMIGRATE", "EXEC":
						kind = "storage"
					}
					if persistent.MatchString(printNode(selector.X)) {
						kind = "storage"
					}
					if important.MatchString(method) {
						kind = "flow"
					}
					if kind != "" {
						key := kind + ":" + printNode(call.Fun)
						calls[key] = append(calls[key], printNode(call))
					}
					return true
				})
				risks := []string{}
				if batch {
					risks = append(risks, "partial_failure")
				}
				if dependency {
					risks = append(risks, "dependency_outcomes")
				}
				functions = append(functions, reviewFunction{name, printNode(d.Body), risks})
				for key, values := range calls {
					sort.Strings(values)
					add(strings.SplitN(key, ":", 2)[0], name+"/"+key, strings.Join(values, "\n"))
				}
				// A loop/branch around the same storage call changes fanout or retries
				// even when the call expression itself is unchanged.
				for key := range calls {
					if strings.HasPrefix(key, "storage:") {
						add("flow_review", name+"/storage_behavior", printNode(d.Body))
						break
					}
				}
			}
		}
		out[path] = result{Entries: entries, Review: functions, Error: extractionError}
	}
	if err := json.NewEncoder(os.Stdout).Encode(out); err != nil {
		panic(err)
	}
}
