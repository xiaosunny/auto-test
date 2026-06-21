def test_framework_packages_import():
    import framework
    import framework.config
    import framework.cli
    import framework.remote
    import framework.case
    import framework.actions
    import framework.verifiers
    import framework.observability
    import framework.orchestrator
    import framework.report

    assert framework.__version__ == "0.1.0"
