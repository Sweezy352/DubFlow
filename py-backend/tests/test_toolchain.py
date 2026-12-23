import sys


def test_backend_uses_the_locked_python_minor():
    assert sys.version_info[:3] == (3, 14, 11)
