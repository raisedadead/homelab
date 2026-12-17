.PHONY: build setup model assets dashboard validate test preview display-preview

build: test

setup: node_modules/.installed
	uv sync --locked
	.venv/bin/python scripts/renderer.py

node_modules/.installed: package.json package-lock.json
	npm ci --ignore-scripts --no-audit --no-fund
	touch $@

model: setup
	.venv/bin/python scripts/model.py

assets: model
	node scripts/asset.mjs

dashboard: assets
	.venv/bin/python scripts/card.py

validate: dashboard
	node scripts/validate.mjs

test: validate
	.venv/bin/python -m unittest discover -s tests
	node tests/preview.mjs
	node tests/monitor.mjs
	node tests/compare.mjs
	node tests/display.mjs
	node tests/read-only.mjs

display-preview:
	.venv/bin/python -B -m scripts.display_preview

preview:
	node scripts/serve.mjs
