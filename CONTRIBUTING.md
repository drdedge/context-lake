# Contributing

## Contributions from outside

David Edgeley owns this code and licenses it to businesses separately ([LICENSING.md](LICENSING.md)), which needs the rights to every line. Open an issue first. Code from anyone else is merged only after they have signed an agreement giving the owner the right to license it both ways.

## Before you merge

No Git host tests pull requests or `main` by itself. GitHub's checks start by hand only, and other hosts have none until you add them ([your own copy](docs/guides/own-copy.md)). **Whoever merges runs the full set first.**

1. Bring the branch up to date with `main`, in a clean clone. Test the files exactly as they will be on `main`.
2. Run every check below. If one fails, don't merge. Never skip, weaken or delete a test to get a pass.
3. Record the results in the pull request's description: the commit tested, each check with its result, and anything that ran differently or could not run.
4. If `main` or the branch changes before you merge, run the set again.
5. After the merge, check that `main` holds the files you tested: `git rev-parse origin/main^{tree}` prints the same value as `git rev-parse HEAD^{tree}` did in the tested clone.

## The full set

You need Python 3.14 and 3.15, Node 24, ripgrep and Docker. On Windows, use WSL. Run everything from the top folder of the clone.

Set up, in a separate virtual environment for each Python version:

```bash
python -m pip install -c constraints.txt -e ".[dev,postgres]"
(cd apps/web && npm ci)
(cd tests/e2e && npm ci && npx playwright install chromium)
export PYTHONUTF8=1
```

| Check | Command | Python |
|---|---|---|
| Web app: types, build, unit tests | `(cd apps/web && npm run build && npm test)` | none |
| Oracles and browser tests | `python scripts/verify.py` | 3.14 and 3.15 |
| All Python tests on SQLite | `python -m pytest -q tests --ignore=tests/e2e` | 3.14 and 3.15 |
| All Python tests on PostgreSQL | see below | 3.14 |
| Container image | `docker build --tag ecl:check . && scripts/check_image.sh ecl:check` | none |

`scripts/verify.py` redraws `docs/screenshots`. Restore those files unless you meant to change them.

For PostgreSQL, start an empty database, then run the tests against it:

```bash
docker run --detach --name ecl-pg --publish 127.0.0.1:5432:5432 \
  --env POSTGRES_USER=lake --env POSTGRES_DB=lake --env POSTGRES_HOST_AUTH_METHOD=trust postgres:17
until docker exec ecl-pg pg_isready -U lake; do sleep 1; done
ECL_TEST_POSTGRES_URL=postgresql://lake@localhost:5432/lake python -m pytest -q tests --ignore=tests/e2e
docker rm --force ecl-pg
```

## Before a release

On GitHub, run its checks once on the commit you will deploy: open Actions, choose CI, then "Run workflow". It runs the same checks on clean machines, which also catches anything that only works on yours. It uses about 35 minutes of the account's GitHub Actions allowance. Deploy only when it passes. On another Git host, run the full set on a clean machine instead.

A check you add to the full set goes in both this file and `.github/workflows/ci.yml`.
