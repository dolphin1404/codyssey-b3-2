#!/bin/sh
set -eu

project_dir=$(CDPATH= cd "$(dirname "$0")" && pwd -P)

python_usable() {
    command -v "$1" >/dev/null 2>&1 &&
        "$1" -c 'import sys; sys.exit(sys.version_info < (3, 9))'
}

demo_python=''
if [ -n "${GITGEN_PYTHON:-}" ]; then
    if ! python_usable "$GITGEN_PYTHON"; then
        echo '[데모 오류] GITGEN_PYTHON이 Python 3.9 이상의 실행 파일을 가리키는지 확인하세요.' >&2
        exit 1
    fi
    demo_python=$GITGEN_PYTHON
else
    for candidate in \
        "${VIRTUAL_ENV:+$VIRTUAL_ENV/bin/python}" "$project_dir/.venv/bin/python" \
        python3 /opt/homebrew/bin/python3 /usr/local/bin/python3 \
        /Library/Frameworks/Python.framework/Versions/*/bin/python3 \
        /opt/homebrew/opt/python@3.*/libexec/bin/python3 \
        /usr/local/opt/python@3.*/libexec/bin/python3; do
        [ -n "$candidate" ] || continue
        if python_usable "$candidate"; then
            demo_python=$candidate
            break
        fi
    done
fi
if [ -z "$demo_python" ]; then
    echo '[데모 오류] Python 3.9 이상을 찾지 못했습니다. python3 --version으로 버전을 먼저 확인하세요.' >&2
    echo 'Mac에 Python 3.10 이상을 설치하거나, 이미 설치한 실행 파일을 GITGEN_PYTHON에 지정하세요. README에 예시가 있습니다.' >&2
    exit 1
fi

demo_live=0
expect_provider=0
for argument in "$@"; do
    if [ "$expect_provider" -eq 1 ]; then
        case "$argument" in
            copa|openai) expect_provider=0; continue ;;
            *) demo_live=0; break ;;
        esac
    fi
    case "$argument" in
        --live) demo_live=1 ;;
        --step|--provider=copa|--provider=openai) ;;
        --provider) expect_provider=1 ;;
        *) demo_live=0; break ;;
    esac
done

if [ "$demo_live" -eq 1 ] && [ "$expect_provider" -eq 0 ] && [ -n "${AI_API_KEY:-}" ]; then
    if ! command -v git >/dev/null 2>&1; then
        echo 'Git을 설치하고 git을 PATH에 추가하세요.' >&2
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
