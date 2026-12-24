# Your own copy

How a firm takes this code into its own Git host, builds it inside its own network and runs it with nothing depending on where the code came from. It is also where a security review should start.

## 1. Take the code

Agree a [commercial licence](#6-licence-and-ownership) first. Then create an empty repository on your Git host (GitLab, Azure DevOps, Bitbucket, GitHub Enterprise or any other), then copy `main` with its history:

```bash
git clone --single-branch --branch main <address of the code you were given> enterprise-context-lake
cd enterprise-context-lake
git remote set-url origin https://git.example.com/your-team/enterprise-context-lake.git
git push -u origin main
```

Take `main` only. Other branches are unfinished work and are not meant to be handed over. If you would rather start with one clean commit, copy the files without the `.git` folder. The code runs the same. The design notes point to commit `d84b071` for removed features. It is only in the original development history, so a published copy does not have it.

Then change what is yours to change:

| What | Where |
|---|---|
| Your firm, teams, people and topics | your own organisation file, from [config/org.example.yaml](../../config/org.example.yaml). Keep it outside this repository: it lists people |
| The address staff install the assistant plugin from | `git.example.com/your-team` in [plugin/README.md](../../plugin/README.md), runbooks [01](../runbooks/01-claude-code-mcp.md) and [02](../runbooks/02-codex-mcp.md) |
| Who may approve what | [approval_rules.yaml](../../packages/core/context_core/approval_rules.yaml), or your own file named in `CONTEXT_LAKE_APPROVAL_RULES` |
| The links to a live demo | [README.md](../../README.md) and [apps/web/demo](../../apps/web/demo/README.md) name a public page on invented data. Remove them, or host your own build of the demo |

Nothing in the app or its build needs GitHub. `.github/workflows/ci.yml` is the only file for it. On another host, delete it and run the commands in [CONTRIBUTING.md](../../CONTRIBUTING.md) from your own pipeline. They are ordinary shell commands and need Python 3.14 and 3.15, Node 24, ripgrep and Docker.

## 2. Build inside your network

By default the build fetches four things. Each can come from your own mirror:

| What | From | To use your own |
|---|---|---|
| Base images `node:24-slim` and `python:3.14-slim` | Docker Hub | `--build-arg NODE_IMAGE=...` and `--build-arg PYTHON_IMAGE=...` |
| JavaScript packages | registry.npmjs.org | `--build-arg NPM_CONFIG_REGISTRY=...` |
| Python packages | pypi.org | `--build-arg PIP_INDEX_URL=...` |
| ripgrep | deb.debian.org | a Python base image that already has `rg`, or that points at your Debian mirror |

```bash
docker build --tag ecl:1 \
  --build-arg NODE_IMAGE=registry.example.com/base/node:24-slim \
  --build-arg PYTHON_IMAGE=registry.example.com/base/python:3.14-slim-ripgrep \
  --build-arg NPM_CONFIG_REGISTRY=https://packages.example.com/npm/ \
  --build-arg PIP_INDEX_URL=https://packages.example.com/pypi/simple \
  .
scripts/check_image.sh ecl:1
```

- **Mirrors that need a login.** Build settings stay readable in the image, so never put a password in one. Leave out the last two settings and pass your usual files instead: `--secret id=npmrc,src=$HOME/.npmrc --secret id=pipconf,src=$HOME/.config/pip/pip.conf`.
- **Your own certificate authority.** Add its certificate to both base images, and set `NODE_EXTRA_CA_CERTS` and `PIP_CERT` in them.
- **Exact versions.** `constraints.txt` fixes every Python package and the `package-lock.json` files fix every JavaScript package, so two builds install the same versions (setuptools, used only while building, is the exception). To fix the base images too, name them by digest (`python@sha256:...`).
- **The hosted agents** have their own image, `agents/Dockerfile`. It takes `PYTHON_IMAGE`, `PIP_INDEX_URL` and the `pipconf` secret. It needs no packages unless you add the optional `anthropic` library, whose version is not fixed.

## 3. Run it

[Runbook 07](../runbooks/07-deploy-coolify.md) has every setting. It uses Coolify as its example, but the lake is one ordinary container with one volume. If an internal portal hosts your applications and signs people in, two settings connect the lake to it: `ECL_PORTAL_APP` and `ECL_PORTAL_HEADER_PREFIX`. For a plain sign-on proxy use the [proxy module](../runbooks/07-deploy-coolify.md#another-single-sign-on-proxy), which needs two headers. Back it up with [runbook 06](../runbooks/06-backup-restore.md).

## 4. What leaves the network, and when

| Part | Outbound traffic |
|---|---|
| The lake's server | **None.** It calls no model, no licence server and no update service, and sends no usage data. You can block all outbound traffic. Two options change that: Entra sign-in fetches Microsoft's signing keys, and PostgreSQL connects to your database |
| The web app, "How it works" and the API page at `/docs` | None. The browser loads everything from the lake |
| **People's assistants** (Claude Code, Codex and others) | **Everything an assistant reads from the lake goes to that assistant's model provider**, under your firm's contract with it. This is the main route out, and it runs on people's machines, not on the server. Decide which assistants may connect, and which people may hold tokens |
| Hosted agents, if you run them | Only to the lake, unless you give them a model. With `ECL_AGENT_MODEL=claude` the pages they check go to Anthropic, and if you switch on LangSmith tracing, public-side pages go there too. Private-side text is held back until you set `ECL_AGENT_PRIVATE_MODEL=allowed` |
| Learning from traces (`ecl-traces`), if someone uses it | Reads from the trace store you name, such as LangSmith |
| `plugin/langsmith/push_skills.py`, if someone runs it | Sends three of the plugin's generic skills to LangSmith, nothing from the lake |

## 5. For the security review

| Question | Where to look |
|---|---|
| Third-party packages and their licences | [Third-party packages](../third-party.md), written from the locked versions |
| A software bill of materials and known vulnerabilities | Scan the built image with your own tool. Neither is kept here, because both go out of date |
| Who can see what, and the information barrier | [ADR-003](../adr/ADR-003-security-mnpi-acls-and-identity.md), [ADR-013](../adr/ADR-013-viewer-access-and-sign-in-modules.md), and the tests in `tests/test_security_redteam.py` |
| Sign-in and tokens | [Technical overview](../technical-overview.md) and [runbook 07](../runbooks/07-deploy-coolify.md) |
| What assistants may do, and how to switch tools off | [Tools for assistants](tools-for-assistants.md) |
| Who approves a change | [ADR-021](../adr/ADR-021-small-fixes-and-second-stewards.md) |
| What is stored about people | [ADR-019](../adr/ADR-019-usage-counts.md) for usage; personal notes are private to their owner |

Three things to know before you start:

- **Text is not encrypted by the app.** The database is an ordinary file on the volume. Use an encrypted disk, and treat backups the same way.
- **The sign-on proxy is part of the security.** The app trusts the headers it sends, so nothing else may reach the container's port.
- **No outside party has tested it.** The security tests here were written with the code.

## 6. Licence and ownership

David Edgeley owns the code. A firm needs a commercial licence from its owner, agreed in writing, before it uses the lake in its business, a pilot included. The free licence in the repository covers individuals and other noncommercial use only: see [LICENSING.md](../../LICENSING.md).

Holding your own copy of the repository does not make you the owner of the code. What you may change, who may use it and whether there is a fee are set by your commercial licence.

The third-party packages keep their own licences. None of those in the image stops the lake being used under either licence.
