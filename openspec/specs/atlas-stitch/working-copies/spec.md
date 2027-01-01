# atlas-stitch/working-copies Specification

## Purpose

Lets the seams of a large atlas be checked in parallel, by several agents or people each working in their own copy of the project, and folds their control-file changes back into the project.

## Requirements

### Requirement: Fork a working copy
A fork command SHALL create a working copy of a project in a new directory. The copy gets the config, control files and fit files, reads the same scans as the original without copying them, and records the control files as they were when the copy was made.

#### Scenario: Copy reads the original scans
- **WHEN** fork creates a copy of a project whose scans directory is relative to the project
- **THEN** commands run in the copy load the same scan files as the original, and no scan is copied

#### Scenario: Existing directory refused
- **WHEN** fork is given a directory that already holds a config
- **THEN** nothing is written and the command reports the existing config

### Requirement: Work in a copy is isolated
Commands run in a working copy SHALL read and write only the copy's files, apart from reading the scans.

#### Scenario: Solve in a copy
- **WHEN** solve and pick run in a working copy
- **THEN** the original project's control and fit files are unchanged

### Requirement: Merge working copies
A merge command SHALL take one or more working copies and apply each copy's control-file changes, relative to the state recorded when it was forked, to the project. Rows a copy added are appended. Rows a copy commented out or deleted are commented out in the project, keeping the copy's reason. The command SHALL print a summary per copy.

#### Scenario: Two copies merged
- **WHEN** copy A added three points and commented out one row, and copy B added two lines
- **THEN** after merging both, the project has the three points and two lines appended, the one row commented out with copy A's reason, and every other row unchanged

#### Scenario: Project changed since the fork
- **WHEN** a row was added to the project after the copy was forked
- **THEN** merging the copy keeps that row

#### Scenario: Conflicting edits
- **WHEN** two copies add rows with the same feature name on the same plate at different positions
- **THEN** merge writes nothing and reports the conflicting rows
