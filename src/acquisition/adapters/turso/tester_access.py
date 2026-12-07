"""Remote intake uses the same native writer with a guarded Hrana commit."""


def guard_remote_commit(connection, access):
    connection.guard_commit(access, access.commit_deadline)
