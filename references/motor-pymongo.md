# Motor (async MongoDB) and MongoDB Injection / Schema Validation

- Source: https://motor.readthedocs.io/en/stable/tutorial-asyncio.html ; https://www.mongodb.com/docs/manual/faq/fundamentals/ ; https://www.mongodb.com/docs/manual/core/schema-validation/
- Retrieved: 2026-12-16
- Version: Motor docs describe Motor 3.7.1 (repo pins 3.3.1, so APIs may differ slightly). MongoDB manual pages were the 9.0 (Current) docs.

## Key points

Motor
- Create one `AsyncIOMotorClient` at startup and reuse it; per-request clients hurt performance. The constructor does not connect; the first operation does.
- Server-contacting methods (`insert_one`, `find_one`, `count_documents`, `update_one`, `delete_many`, `command`, ...) must be awaited. Getting a database/collection and calling `find()` need no await.
- `find()` returns a cursor and does no I/O until `to_list(length)` or `async for`. `to_list` needs a `length` to stop unbounded buffering (the docs' stated reason).
- Deprecation notice on the page: Motor is to be deprecated on 14 May 2026, with critical fixes until 14 May 2027; the docs recommend moving to the PyMongo Async driver.

MongoDB injection
- Because queries are BSON objects rather than strings, classic SQL-style string injection does not apply.
- The FAQ does not discuss operator injection by name. If an app passes user-supplied objects directly as a filter, a client could send operators such as `$ne`; that is general guidance, not stated on the page.
- Server-side JavaScript (`$where`, `mapReduce`, `$accumulator`, `$function`) runs arbitrary JS; it can be disabled (`--noscripting` or `security.javascriptEnabled: false`), and most operations do not need it.

Schema validation
- Validation rules (types, value ranges, allowed values) can be attached to a collection. By default invalid inserts/updates are rejected; alternatively they can be allowed with a logged warning.
- The overview page does not define `validationLevel`, `validationAction` or `$jsonSchema`; it links to subpages (not fetched), so those details are unverified here.

## Applies to medios-api

- Build one Motor client in the FastAPI lifespan/startup, store it on app state, close it on shutdown; inject the database through a `Depends`.
- Never pass request JSON as a Mongo filter. Validate with Pydantic models (typed `str`/`int`/ObjectId fields, `extra="forbid"`) so a field like `{"$ne": null}` is rejected before reaching a query; reject keys starting with `$` in any free-form dict.
- Do not use `$where`/server-side JS; consider disabling JS on the deployment.
- Always bound result sets: `to_list(length=N)` or `async for` with `.limit()`; paginate patient/record listings.
- Treat Motor's announced deprecation as a roadmap item: keep DB access behind a thin repository layer to ease a later move to PyMongo Async; check whether pinned 3.3.1 works with the planned Python 3.12+ and newer PyMongo.
- Consider collection-level schema validation as defense in depth for medical records (verify exact options in the 9.0 subpages before use).
