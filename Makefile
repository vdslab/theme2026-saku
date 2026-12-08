.PHONY: help format format-check typecheck

help:
	@printf '%s\n' 'make format        Python ファイルを整形する' \
	               'make format-check  整形が必要なファイルを確認する' \
	               'make typecheck     Pyright で型を検査する'

format:
	./scripts/format_python.sh

format-check:
	./scripts/format_python.sh --check

typecheck:
	./scripts/check_types.sh
