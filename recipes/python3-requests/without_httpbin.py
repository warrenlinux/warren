"""Warren: a pytest plugin that leaves out the tests of requests that ask for the
server httpbin.  pytest-httpbin and its web framework are not packaged."""


def pytest_collection_modifyitems(config, items):
    gone = [i for i in items
            if {"httpbin", "httpbin_secure"} & set(i.fixturenames)]
    config.hook.pytest_deselected(items=gone)
    items[:] = [i for i in items if i not in gone]
