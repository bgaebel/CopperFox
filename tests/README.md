# tests

Run with `python -m unittest discover -s tests` (stdlib unittest).

Only commit Altium sample files that are freely licensed (own minimal examples); the unit tests
build their boards and sheets with altium-monkey. Customer or company designs stay outside the
repository: tests that replay real projects read them through the environment variable
`CFX_TESTDATA` (the DA08 electronics folder) and are skipped without it. The template's blank
sheet is found through `CFX_TEMPLATE` or its usual place in the Dropbox folder.
