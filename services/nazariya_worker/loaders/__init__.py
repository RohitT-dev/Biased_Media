"""Stats loaders: NCRB (crime), Jal Jeevan Mission (water), PMGSY (rural roads), MoSPI PLFS (jobs).

Each loader has a pure `parse_*` function (unit-tested with sample rows) and an async `load_*` that writes to the DB.
"""
