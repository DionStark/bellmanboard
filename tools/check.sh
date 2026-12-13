#!/bin/sh
# One check before every push (review 12.12): a name that a refactor
# lost, an unused import, then the whole test suite.  GitHub runs the
# same two steps on every push and does not deploy if either fails.
#
#   sh tools/check.sh              run it by hand
#   sh tools/check.sh --install    also run it before every `git push`
set -e
cd "$(dirname "$0")/.."

if [ "$1" = "--install" ]; then
    printf '#!/bin/sh\nexec sh tools/check.sh\n' > .git/hooks/pre-push
    chmod +x .git/hooks/pre-push
    echo "pre-push check installed"
fi

python3 -m pyflakes --version >/dev/null 2>&1 || \
    python3 -m pip install -q pyflakes 2>/dev/null || \
    python3 -m pip install -q --break-system-packages pyflakes
# i18n_fr.py is left out: its repeated keys are old, kept on purpose
# (existing French keys are never changed)
python3 -m pyflakes $(ls bellmanboard/*.py | grep -v i18n_fr) tests tools
echo "pyflakes: clean"
BB_PBKDF2_ROUNDS=1000 python3 -m unittest discover -s tests -q
