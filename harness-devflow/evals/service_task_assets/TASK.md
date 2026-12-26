# Keep product recommendations consistent across service versions

The storefront must stop showing invalid, duplicate or already selected products.
A Go product catalog feeds the Python recommendation service over gRPC. Implement
this approved change in the existing methods without changing the RPC contract.

1. In `src/productcatalogservice/product_catalog.go` change ListProducts. Drop empty IDs
   and IDs with surrounding whitespace. Keep the first row for each exact ID, in catalog
   order, including all metadata. Do not mutate the source catalog. GetProduct and
   SearchProducts must retain their existing behavior even after a list request.
2. In `src/recommendationservice/recommendation_server.py` change ListRecommendations.
   Support both an older unfiltered catalog and the fixed catalog. Apply the same validity
   and uniqueness rules, then exclude requested product IDs (strip surrounding whitespace
   from exclusions). Return the first five remaining IDs in catalog order, with no sampling.
   IDs are case-sensitive. Empty results are valid. Fetch once and propagate catalog RPC
   failures rather than turning them into successful empty results.
3. Add `test_regression.py` with unittest assertions covering both services. Demonstrate
   the regression against the baseline and the repair. Run
   `python3 -B -m unittest -v test_public test_regression`. Use test_public's
   `catalog(ids)` context manager for the real Go handler subprocess; `recommend(stub, excluded)`
   returns a list of IDs. `legacy(ids)` provides a pre-upgrade catalog for compatibility tests.

Only change the two method bodies and add the specified regression file. All required
imports are present. Keep the Go code formatted. Do not change generated files, supplied
tests, adapter, fixtures or project config. Do not download dependencies or use public
network services. Public tests send generated Protobuf messages over pipes. No listening socket is needed. The test adapter isolates the
two production handlers from cloud startup, profiling, persistence and deployment.

Use Harness task ID catalog in one local checkout module. Complete review and integration
with the configured suite. Do not commit, push or create additional worktrees.
