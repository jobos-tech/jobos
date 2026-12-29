"""The test modules of one part of several, so that several jobs can share the tests:

    python -B -m unittest $(python -B tests/parts.py 2 3)

runs the second of three parts, in a POSIX shell and in PowerShell. The modules are dealt out by the
time that they take: the longest first, each into the part that has the least so far. So the parts
take about as long as each other, and a run waits for the longest of them. The same tree is dealt
out alike on every system. The workflow for GitHub has a job for each part; a person runs all the
tests at once.

`SECONDS` has the modules that take long. The seconds are those of a run of the workflow on
December 29, 2026, on the slowest of its three systems, or an estimate where a module has become
much faster since. Those of the icon are from a run on another Linux computer, because the workflow
had not run them by then. They need not be exact, and a module that has become much slower or much
faster gets its new ones.
"""

import sys
from pathlib import Path

SECONDS = {
    "test_care_uninstall_states": 276,
    "test_care_uninstall_files": 217,
    "test_reader_chromeuse": 133,
    "test_care_uninstall_roles": 123,
    "test_accounts": 93,
    "test_care_uninstall_tool": 73,
    "test_macos_sign_build": 54,
    "test_macos_sign": 50,
    "test_page_search_browser": 49,
    "test_server_transcribe": 48,
    "test_install_scripts": 45,
    "test_care_uninstall_plan": 45,
    "test_page_stretch_browser": 40,
    "test_recorder_ring_away": 40,
    "test_care_agents_remove": 36,
    "test_setup": 36,
    "test_autostart": 35,
    "test_fast_words_order": 35,
    "test_icon_watch": 32,
    "test_page_variables_browser": 32,
    "test_variables_cli": 31,
    "test_building": 30,
    "test_client_cli": 30,
    "test_recorder_listening": 30,
    "test_recorder_x11": 30,
    "test_care_update_macos": 29,
    "test_hermes_install_screens": 28,
    "test_plugin_clock": 28,
    "test_accounts_look": 27,
    "test_page_views_browser": 26,
    "test_care_agents_deliver": 25,
    "test_hermes_plugin": 25,
    "test_repairs10_uploader_leave": 25,
    "test_fast_words_child": 24,
    "test_page2_sight": 24,
    "test_reader_run_worker": 24,
    "test_text_frame": 24,
    "test_hermes_plugin_memory": 23,
    "test_recorder_supervisor": 23,
    "test_hermes_install": 22,
    "test_macos_permissions": 22,
    "test_server_meetings": 22,
    "test_text_pass": 22,
    "test_care_update_window": 21,
    "test_icon_autostart": 20,
    "test_recorder_modules_document": 20,
    "test_repairs10_server_pairings": 20,
    "test_care_uninstall_outside": 20,
    "test_repairs8_setup_small": 19,
    "test_care_records_crash": 18,
    "test_icon_process": 18,
    "test_reader_redraw": 18,
    "test_repairs5_autostart": 18,
    "test_talk": 18,
    "test_repairs8_server_request": 17,
    "test_fast_words_transcript": 16,
    "test_hermes_plugin_answers": 16,
    "test_variables_api": 16,
    "test_care_agents_list": 15,
    "test_front_feeder": 15,
    "test_icon_linux_menu": 15,
    "test_icon_uninstall": 15,
    "test_page_hours_browser": 15,
    "test_reader_teams_page": 15,
    "test_repairs8_server_installed": 15,
}
"""The modules that take 15 seconds or more on one of the systems, and how many on the slowest."""

OTHERS = 3
"""The seconds that every other module counts for. Most take less, and some up to fifteen."""


def modules(part: int, parts: int) -> list:
    """The files of a part, by their names, as `unittest` takes them from the root of the
    repository."""
    if not 1 <= part <= parts:
        raise ValueError(f"part {part} of {parts}: the parts are numbered from 1")
    found = sorted(path.stem for path in Path(__file__).resolve().parent.glob("test*.py"))
    takes, dealt = [0] * parts, [[] for _ in range(parts)]
    # Of modules that take as long as each other, `sorted` leaves the first by name in front.
    for name in sorted(found, key=lambda name: -SECONDS.get(name, OTHERS)):
        least = takes.index(min(takes))
        takes[least] += SECONDS.get(name, OTHERS)
        dealt[least].append(f"tests/{name}.py")
    return sorted(dealt[part - 1])


if __name__ == "__main__":
    print("\n".join(modules(int(sys.argv[1]), int(sys.argv[2]))))
