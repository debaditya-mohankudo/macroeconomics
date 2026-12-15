# vault_viewer

Read-only browser for the Obsidian vault: folder tree, full-text search, rendered markdown
(tables, tasks, code, frontmatter, `[[wikilinks]]`, image embeds), outline, outgoing links, backlinks.

    uv run python tools/vault_viewer/server.py      # then open http://127.0.0.1:8765

Options: `--vault DIR`, `--port N`. The ↻ button rescans the vault; `/` focuses search.

Read-only by construction: GET/HEAD only (else 405), binds 127.0.0.1, Host header checked,
paths resolved and confined to the vault, dot-folders hidden, only `.md` and image/PDF media served,
note HTML escaped. The server never opens a file for writing. It holds vault text in memory only;
nothing is copied into this repo.
