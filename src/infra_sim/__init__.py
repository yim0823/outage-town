"""An infrastructure simulator: one YAML file is one company, and the company runs.

Requests arrive, services call each other, a bad release or a lost server spreads through the calls,
the monitoring tools themselves break, and a restart or a rollback changes what happens next. An
agent sees it the way it would see a real company: through the HTTP APIs of five public tools.

    python -m infra_sim play  company.yaml scenario.yaml    # watch it as text, no agent
    python -m infra_sim serve company.yaml scenario.yaml    # the tools, on local ports

This package knows nothing about any particular agent, and imports none.

Companies and scenarios are made up, or come from public sources. A real company's services, call
graph, naming, alert limits, incidents or log lines do not go into a file here, renamed or not; a file
that fits a real company is written and kept at that company.
"""

from infra_sim.company import Company, CompanyError, load_company
from infra_sim.scenario import Scenario, draw_scenario, load_scenario
from infra_sim.world import World

__all__ = [
    "Company",
    "CompanyError",
    "Scenario",
    "World",
    "draw_scenario",
    "load_company",
    "load_scenario",
]
