"""Deployr package entry points. Keep the dashboard lazy for Python 3.9."""
from importlib.metadata import version


def installed_version():
    return version("deployr")
