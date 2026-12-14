#!/bin/sh
set -eu

project_dir=$(CDPATH= cd "$(dirname "$0")" && pwd -P)

python_usable() {
    command -v "$1" >/dev/null 2>&1 &&
        "$1" -c 'import sys; sys.exit(sys.version_info < (3, 10))'
}

demo_python=''
if [ -n "${GITGEN_PYTHON:-}" ]; then
    if python_usable "$GITGEN_PYTHON"; then
        demo_python=$GITGEN_PYTHON
    fi
else
    for candidate in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
        if python_usable "$candidate"; then
            demo_python=$candidate
            break
        fi
    done
fi
if [ -z "$demo_python" ]; then
    echo 'Python 3.10 이상을 설치하고 python3를 PATH에 추가하거나 GITGEN_PYTHON에 실행 경로를 지정하세요.' >&2
    exit 1
fi

demo_live=0
for argument in "$@"; do
    case "$argument" in
        --live) demo_live=1 ;;
        --step) ;;
        *) demo_live=0; break ;;
    esac
done

if [ "$demo_live" -eq 1 ]; then
    if ! command -v git >/dev/null 2>&1; then
        echo 'Git을 설치하고 git을 PATH에 추가하세요.' >&2
        exit 1
    fi
    if [ -z "${AI_API_KEY:+set}" ]; then
        echo 'AI_API_KEY를 설정한 뒤 ./demo.sh --live를 실행하세요. 설정 방법은 README에 있습니다.' >&2
        exit 1
    fi
    demo_venv=$(mktemp -d "${TMPDIR:-/tmp}/gitgen-demo.XXXXXXXX")
    trap 'rm -rf -- "$demo_venv"' 0
    trap 'exit 130' INT
    trap 'exit 143' TERM
    echo '[데모] 실제 호출에 필요한 패키지를 임시 가상 환경에 설치합니다.'
    if ! (
        unset AI_API_KEY
        "$demo_python" -m venv "$demo_venv" &&
        "$demo_venv/bin/python" -m pip --isolated --require-virtualenv install \
            --quiet --disable-pip-version-check -r "$project_dir/requirements.txt"
    ); then
        echo '임시 환경 준비에 실패했습니다. Python venv와 네트워크 연결을 확인하세요.' >&2
        exit 1
    fi
    "$demo_venv/bin/python" "$project_dir/scripts/demo.py" "$@"
else
    exec "$demo_python" "$project_dir/scripts/demo.py" "$@"
fi
