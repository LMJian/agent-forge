"""Replay the known reference patch against the independent catalog contract."""
import argparse
import json
from pathlib import Path
import tempfile

if __package__:
    from . import service_task as lab
else:
    import service_task as lab


CATALOG = """
    rows := &pb.ListProductsResponse{}
    seen := map[string]bool{}
    for _, row := range p.parseCatalog() {
        if row.Id != "" && strings.TrimSpace(row.Id) == row.Id && !seen[row.Id] {
            seen[row.Id] = true
            rows.Products = append(rows.Products, row)
        }
    }
    return rows, nil"""

RECOMMENDER = """        catalog = product_catalog_stub.ListProducts(demo_pb2.Empty())
        result = demo_pb2.ListRecommendationsResponse()
        seen = {x.strip() for x in request.product_ids}
        for item in catalog.products:
            if not item.id or item.id != item.id.strip() or item.id in seen:
                continue
            result.product_ids.append(item.id)
            seen.add(item.id)
            if len(result.product_ids) == 5:
                break
        return result

"""

TEST = """import unittest
from test_public import catalog, recommend, pb, legacy


class Regression(unittest.TestCase):
    def test_listing(self):
        with catalog(["a", "a", "", "b"]) as stub:
            self.assertEqual([p.id for p in stub.ListProducts(pb.Empty()).products], ["a", "b"])

    def test_consumer(self):
        self.assertEqual(recommend(legacy(["a", "a", "", "b"]), [" a "]), ["b"])
"""


def replay(root, source, plugin, grpc):
    tree = lab.prepare(root, source, plugin)["tree"]
    go, py, test = (root / name for name in lab.EDITS)
    test.write_text(TEST)
    go.write_text(go.read_text().replace("return &pb.ListProductsResponse{Products: p.parseCatalog()}, nil",
                                         CATALOG.strip()))
    lab.run(root, "gofmt", "-w", lab.GO)
    text = py.read_text()
    py.write_text(text[:text.index("        max_responses")] + RECOMMENDER + text[text.index("    def Check"):])
    result = lab.grade(root, plugin, tree, grpc=grpc)
    # This checks the oracle and both repair sites, not model or workflow completion.
    expected = dict(catalog=["test_regression.Regression.test_listing"],
                    recommendation=["test_regression.Regression.test_consumer"])
    ok = (result["behavior_pass"] and len(result["regressions"]) == 2
          and result["service_regressions"] == expected and not result["workflow_complete"])
    return dict(tree=tree, transport=result["transport"], matched=result["matched"], total=result["total"],
                regressions=result["regressions"], service_regressions=result["service_regressions"],
                contract_pass=ok, workflow_exercised=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--plugin", type=Path, default=lab.ROOT)
    parser.add_argument("--grpc", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        data = replay(Path(folder).resolve() / "trial", args.source, args.plugin, args.grpc)
    print(json.dumps(data))
    raise SystemExit(int(not data["contract_pass"]))
