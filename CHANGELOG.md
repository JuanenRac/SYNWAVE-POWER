# Changelog

All notable changes to this project are documented here.

## [Unreleased]

- CI: the CodeQL actions are updated to their current revision.

## [0.0.2] - Load shedding model and up to date project information

- README (eight languages) and architecture page: what the repository does today and the current number of automated tests.
- CI: a push starts the workflow only on `main`, so a pull request is checked once.
- Project manifest: `evidence` is now `simulator`, from `tests/test_power_model.py` and `tests/test_supply.py` (the models of the power-up and of the supply supervision fed with simulated values, `unittest`). The maturity does not change; nothing has run on hardware.
- README (eight languages): the number of automated tests of the CI.
- Host model of switching loads off when power runs short (`tools/load_shed.py`): the service USB first and the front colour LEDs after, back one at a time in reverse, never the reference outputs; thresholds from a private file, the ones in `data/` are invented. It switches nothing.
- The project manifest and the texts of the README files (eight languages) describe what the repository does today in place of calling it a skeleton.
- README (eight languages): the quick facts give the number of automated tests. The list of repositories includes SYNWAVE-IOS.

## [0.0.1] - DC input and power-up models

- Repository skeleton: Design folders and a rail map with every value to be decided; test.

### Added

- Host models of the DC input of a unit (`tools/supply_input.py`: start and stop thresholds with a gap, a hold time, a latched over-voltage) and of the supply of the power amplifier (`tools/pa_supply.py`: on only by order with the interlock closed, latched on any doubt, never back on its own). The limits of a unit are read from a private file (`SYNWAVE_SUPPLY_MODEL`); `data/supply_model.json` holds invented examples. Simulation only, with tests.

- Host model of the power-up order and the rail limits (`tools/power_model.py`): rails come up one after another with a delay and a time limit, each rail is watched against a voltage window and a current limit, and any fault switches everything off last rail first and stays latched until reset. The order and every limit are read from `data/sequence_model.json`; they are placeholders for the model, not the rail map. Tests with fixed values.

- Tests of the limits and failures of the power-up model (`tests/test_power_limits.py`): readings exactly on and just beside the current and voltage limits, readings that are not numbers, timeouts at each step, faults while the next rail starts, repeated requests, and configuration files that are unusable.

### Fixed

- A rail over its voltage window while coming up is now an immediate latched fault; before, it was waited for until the time limit. Regression test in `tests/test_power_limits.py`, in the host model only.
- The power model configuration now refuses a not-a-number or infinite supply limit, nominal voltage or current limit (they passed the budget check before) and an infinite delay or timeout (it ended in an unhandled error instead of a refusal).

### Changed

- README (eight languages) brought up to date from the shared sources: what is here today and the features row of the status table now say what is in the repository.
- The rails of a unit are read from a private file outside the repository (`operating_sequencer`, or the `SYNWAVE_POWER_MODEL` variable); without it the supply never starts. `data/sequence_model.json` stays an example.
- README (eight languages) and architecture page regenerated from the shared sources.
- The name and e-mail of the author are now in the file headers and in an author section of the README in the eight languages.
- README (eight languages): SYNWAVE-UPDATER added to the related repositories.
- The workflows use the newer pinned versions of the actions they call.
