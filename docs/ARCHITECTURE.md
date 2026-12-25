# SYNWAVE-POWER architecture

The design of the power supplies, DC distribution, protections and power-up order.

It serves the carrier and the amplifiers. The rail map is not fixed; the software that manages power lives in SYNWAVE-CONTROL.

Flow: Supplies (DC input) -> SYNWAVE-POWER (rails and protection) -> Modules (carrier and amplifier).

## Today

Empty design folders, a rail map with every value to be decided and a test that keeps it honest, plus a host model of the power-up order and rail limits with placeholder values and tests. The limits of a real unit are read from a private file; without it the model allows no power. There are also host models of the DC input window and of the supervision of the amplifier supply, on invented example values.

A host model also switches loads off when power runs short (`tools/load_shed.py`); it switches nothing real, and its thresholds are invented.

![Architecture](../images/architecture.svg)
