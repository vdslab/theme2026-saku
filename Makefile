.PHONY: help format format-check typecheck gallery gallery-saved gallery-serve web-backend web-frontend web-dev

PATTERN ?= all
COUNT ?= 100

help:
	@printf '%s\n' 'make format         Python ファイルを整形する' \
	               'make format-check   整形が必要なファイルを確認する' \
	               'make typecheck      Pyright で型を検査する' \
	               'make gallery        比較画像と HTML を生成して表示する (PATTERN=all COUNT=100)' \
	               'make gallery-saved  saved.json のグラフを再生成・比較して表示する' \
	               'make gallery-serve  生成済みの比較ギャラリーをサーバーで開く' \
	               'make web-backend    Web デモの FastAPI バックエンドを起動する' \
	               'make web-frontend   Web デモの Vite フロントエンドを起動する' \
	               'make web-dev        バックエンドとフロントエンドを同時に起動する'

format:
	./scripts/format_python.sh

format-check:
	./scripts/format_python.sh --check

typecheck:
	./scripts/check_types.sh

gallery:
	./theme2026-saku/bin/python experiments/generate_comparison_gallery.py --patterns $(PATTERN) --count $(COUNT)

gallery-saved:
	./theme2026-saku/bin/python experiments/generate_comparison_gallery.py --from-saved --output output/comparison_gallery_saved

gallery-serve:
	./theme2026-saku/bin/python experiments/generate_comparison_gallery.py --serve

web-backend:
	PYTHONPATH=.:src ./theme2026-saku/bin/python -m uvicorn web.backend.app:app --reload --port 8000

web-frontend:
	npm --prefix web/frontend run dev

web-dev:
	@trap 'kill 0' EXIT; \
	(PYTHONPATH=.:src ./theme2026-saku/bin/python -m uvicorn web.backend.app:app --reload --port 8000) & \
	(npm --prefix web/frontend run dev) & \
	wait
