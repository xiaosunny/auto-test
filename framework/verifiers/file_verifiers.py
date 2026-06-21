def success(ctx, params):
    return True


def md5_equal(ctx, params):
    return str(params["actual"]) == str(params["expected"])


def size_equal(ctx, params):
    return int(params["actual"]) == int(params["expected"])


def exists_equal(ctx, params):
    return bool(params["actual"]) == bool(params["expected"])


def path_exists(ctx, params):
    from pathlib import Path

    return Path(params["path"]).exists()


def path_not_exists(ctx, params):
    from pathlib import Path

    return not Path(params["path"]).exists()
