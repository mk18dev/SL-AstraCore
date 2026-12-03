# Hosting the dashboard

The dashboard needs its FastAPI process to index a repository, so a host that
only serves files cannot run it. The static snapshot is the way around that: the
exporter records every response the page asks for and the page reads those files
instead of a server.

Live snapshot: <https://mk18dev.github.io/SL-AstraCore/>

## GitHub Pages (used here)

Pages serves the repository's `gh-pages` branch (`build_type: legacy`, path
`/`). The branch holds generated output only; it is rebuilt, not edited.

```bash
astra serve --port 8765                  # copy the printed token
python -m astra.snapshot --token <token> --out /tmp/pages-snap
```

Then publish the directory:

```bash
cd /tmp/pages-snap
printf '' > .nojekyll                    # keep files starting with _ (none today)
git init -b gh-pages
git add -A
git commit -m "docs: publish the dashboard snapshot"
git push --force <repo> gh-pages
```

The repository's Pages source is already set to `gh-pages:/`, so a push is the
whole deploy. Verify with:

```bash
curl -s https://mk18dev.github.io/SL-AstraCore/ | grep -c ASTRA_SNAPSHOT
```

## Vercel

Vercel can serve the same directory as a static project; no build step is
needed. Either point a project at `gh-pages` or deploy the output directory with
`vercel deploy --prebuilt` after `vercel build`. The snapshot is read-only, so
there is no database or environment variable to configure.

## Railway, Render, Fly.io

These run a process, so they can host the *live* dashboard instead of a
snapshot. That needs:

- `astra serve --host 0.0.0.0 --port $PORT` as the start command,
- a persistent volume for the store (`SL-AstraCore_*.db`) and the manifest,
- one repository indexed at build time, because the container cannot see the
  reader's disk,
- `ASTRA_TOKEN` set explicitly, since the generated token only reaches a
  terminal log.

Without the volume and a pre-indexed repository the live dashboard starts empty:
it is honest, but it shows nothing.
