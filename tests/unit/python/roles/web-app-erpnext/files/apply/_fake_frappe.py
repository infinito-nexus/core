"""In-memory stand-in for the slice of Frappe the ERPNext apply scripts call.

Records live in dicts keyed by doctype and name. Inserting a Company does what
ERPNext's controller does on a real site: it refuses a missing ``Transit``
warehouse type or a taken abbreviation, builds a minimal chart of accounts and
picks the default cash account from it.
"""

from __future__ import annotations

import copy
import datetime as dt
import io
import os
import runpy
import sys
from contextlib import redirect_stdout
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

TODAY = dt.date(2026, 10, 22)
COUNTRY_CURRENCIES = {"Germany": "EUR", "United States": "USD"}
CHILD_TABLES = {"Fiscal Year": ("companies",), "User": ("roles",)}
REGIONAL_ADDRESS_TEMPLATES = {"Germany": "{{ address_line1 }} (de)"}
WIZARD_DATA = {
    "designation.txt": ["CEO"],
    "sales_stage.txt": ["Prospecting", "Qualification"],
    "industry_type.txt": ["Software"],
    "marketing_source.txt": ["Campaign"],
    "sales_partner_type.txt": ["Reseller"],
}
DEFAULT_ADDRESS_TEMPLATE = "{{ address_line1 }} (frappe)"
NAME_FIELDS = {
    "Address Template": "country",
    "Company": "company_name",
    "Customer Group": "customer_group_name",
    "Designation": "designation_name",
    "Email Account": "email_account_name",
    "Fiscal Year": "year",
    "Industry Type": "industry",
    "Item Group": "item_group_name",
    "Opportunity Type": "name",
    "Party Type": "party_type",
    "Price List": "price_list_name",
    "Role": "role_name",
    "Sales Partner Type": "sales_partner_type",
    "Sales Stage": "stage_name",
    "Supplier Group": "supplier_group_name",
    "Territory": "territory_name",
    "UOM": "uom_name",
    "User": "email",
    "UTM Source": "name",
    "Warehouse Type": "name",
}


def preset_records(country):
    """Mirror the slice of ``install_fixtures.get_preset_records`` the tests need.

    Args:
        country: country the home territory is named after.

    Returns:
        The wizard's preset records, its empty address template first.
    """
    return [
        {"doctype": "Address Template", "country": country},
        {
            "doctype": "Item Group",
            "item_group_name": "All Item Groups",
            "is_group": 1,
            "parent_item_group": "",
        },
        {
            "doctype": "Territory",
            "territory_name": "All Territories",
            "is_group": 1,
            "parent_territory": "",
        },
        {
            "doctype": "Territory",
            "territory_name": country,
            "is_group": 0,
            "parent_territory": "All Territories",
        },
        {
            "doctype": "Customer Group",
            "customer_group_name": "All Customer Groups",
            "is_group": 1,
            "parent_customer_group": "",
        },
        {
            "doctype": "Supplier Group",
            "supplier_group_name": "All Supplier Groups",
            "is_group": 1,
            "parent_supplier_group": "",
        },
        {
            "doctype": "Party Type",
            "party_type": "Customer",
            "account_type": "Receivable",
        },
        {"doctype": "Party Type", "party_type": "Supplier", "account_type": "Payable"},
        {"doctype": "Opportunity Type", "name": "Sales"},
        {"doctype": "Warehouse Type", "name": "Transit"},
    ]


class LinkValidationError(Exception):
    pass


class DuplicateEntryError(Exception):
    pass


def get_country_info(country):
    """Mirror ``frappe.geo.country_info.get_country_info``.

    Args:
        country: country name.

    Returns:
        The country's data; an unknown country yields only format defaults.
    """
    info = {"date_format": "dd-mm-yyyy", "time_format": "HH:mm:ss"}
    if country in COUNTRY_CURRENCIES:
        info["currency"] = COUNTRY_CURRENCIES[country]
    return info


def _matches(record, filters):
    for field, expected in filters.items():
        value = record.get(field)
        if isinstance(expected, list):
            operator, operand = expected
            if value is None:
                return False
            if operator == "<=" and not value <= operand:
                return False
            if operator == ">=" and not value >= operand:
                return False
        elif value != expected:
            return False
    return True


class FakeDoc:
    def __init__(self, frappe, doctype, values, *, single=False):
        object.__setattr__(self, "_frappe", frappe)
        object.__setattr__(self, "_single", single)
        object.__setattr__(self, "doctype", doctype)
        object.__setattr__(self, "flags", SimpleNamespace())
        tables = {table: [] for table in CHILD_TABLES.get(doctype, ())}
        object.__setattr__(self, "_values", {**tables, **values})

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return self._values.get(name)

    def __setattr__(self, name, value):
        self._values[name] = value

    def get(self, name):
        return self._values.get(name)

    def append(self, table, row):
        self._values[table].append(SimpleNamespace(**row))

    def insert(self, ignore_permissions=False):
        self._values["name"] = self._frappe.insert(self.doctype, self._values)
        return self

    def is_new(self):
        return not self._values.get("name")

    def db_insert(self):
        return self.insert()

    def db_update(self):
        self._frappe.records[self.doctype][self._values["name"]] = copy.deepcopy(
            self._values
        )

    def save(self, ignore_permissions=False):
        if self._single:
            self._frappe.singles[self.doctype] = copy.deepcopy(self._values)
        elif self._values.get("name"):
            self._frappe.records[self.doctype][self._values["name"]] = copy.deepcopy(
                self._values
            )
        else:
            self.insert(ignore_permissions)
        return self


class FakeDb:
    def __init__(self, frappe):
        self._frappe = frappe
        self.committed = False

    def _table(self, doctype):
        return self._frappe.records.get(doctype, {})

    def exists(self, doctype, name):
        if doctype == "DocType":
            return name in self._frappe.doctypes
        return name in self._table(doctype)

    def get_value(self, doctype, filters, fieldname, order_by=None):
        if isinstance(filters, str):
            record = self._table(doctype).get(filters)
        else:
            candidates = [
                r for r in self._table(doctype).values() if _matches(r, filters)
            ]
            if order_by:
                candidates.sort(key=lambda r: r[order_by])
            record = candidates[0] if candidates else None
        if record is None:
            return None
        if isinstance(fieldname, list):
            return tuple(record.get(field) for field in fieldname)
        return record.get(fieldname)

    def set_value(self, doctype, name, fieldname, value):
        self._table(doctype)[name][fieldname] = value

    def commit(self):
        self.committed = True

    def set_default(self, key, value):
        self._frappe.defaults[key] = value

    def get_default(self, key):
        return self._frappe.defaults.get(key)

    def table_exists(self, name):
        return name in self._frappe.tables


class FakeFrappe:
    def __init__(self):
        self.records = {}
        self.singles = {}
        self.defaults = {}
        self.doctypes = {"System Settings", "Global Defaults"}
        self.tables = set()
        self.calls = []
        self.failing_inserts = set()
        self.db = FakeDb(self)

    def make_records(self, records):
        """Mirror ``frappe.desk.page.setup_wizard.setup_wizard.make_records``.

        Args:
            records: records to insert; one that fails is skipped, as Frappe
                logs and skips it.
        """
        for record in records:
            values = dict(record)
            doctype = values.pop("doctype")
            try:
                self.insert(doctype, values)
            except Exception:
                continue

    def seed(self, doctype, name, **values):
        self.records.setdefault(doctype, {})[name] = {**values, "name": name}

    def init(self, site, sites_path):
        self.calls.append(("init", site, sites_path))

    def connect(self):
        self.calls.append(("connect",))

    def clear_cache(self):
        self.calls.append(("clear_cache",))

    def destroy(self):
        self.calls.append(("destroy",))

    def get_doc(self, doctype, name=None):
        if isinstance(doctype, dict):
            values = dict(doctype)
            return FakeDoc(self, values.pop("doctype"), values)
        if name is None:
            return self.get_single(doctype)
        return FakeDoc(self, doctype, copy.deepcopy(self.records[doctype][name]))

    def get_single(self, doctype):
        values = copy.deepcopy(self.singles.get(doctype, {}))
        return FakeDoc(self, doctype, values, single=True)

    def new_doc(self, doctype):
        return FakeDoc(self, doctype, {})

    def get_all(self, doctype, filters=None, pluck=None):
        rows = [
            r for r in self.db._table(doctype).values() if _matches(r, filters or {})
        ]
        return [row[pluck] for row in rows] if pluck else rows

    def insert(self, doctype, values):
        """Store a new record the way the doctype's naming rule names it.

        Args:
            doctype: the record's doctype.
            values: the record's fields, ``__newname`` for prompt-named doctypes.

        Returns:
            The record's name.
        """
        stored = copy.deepcopy(values)
        name = stored.pop("__newname", None) or self._name_of(doctype, stored)
        if name in self.db._table(doctype):
            raise DuplicateEntryError(f"{doctype} {name} exists")
        if (doctype, name) in self.failing_inserts:
            raise LinkValidationError(f"{doctype} {name} cannot be inserted")
        if doctype == "Company":
            self._validate_company(stored)
        if doctype == "Account" and not self.db.exists(
            "Account", stored["parent_account"]
        ):
            raise LinkValidationError(
                f"Could not find Parent Account: {stored['parent_account']}"
            )
        if doctype == "Fiscal Year":
            stored.setdefault("disabled", 0)
            for field in ("year_start_date", "year_end_date"):
                stored[field] = dt.date.fromisoformat(stored[field])
        self.records.setdefault(doctype, {})[name] = {**stored, "name": name}
        if doctype == "Company":
            self._create_chart(name, stored["abbr"])
        return name

    def _name_of(self, doctype, values):
        if doctype == "Account":
            abbr = self.records["Company"][values["company"]]["abbr"]
            return f"{values['account_name']} - {abbr}"
        return values[NAME_FIELDS[doctype]]

    def _validate_company(self, values):
        if not self.db.exists("Warehouse Type", "Transit"):
            raise LinkValidationError("Could not find Warehouse Type: Transit")
        taken = {company["abbr"] for company in self.db._table("Company").values()}
        if values["abbr"] in taken:
            raise LinkValidationError("Abbreviation already used for another company")

    def _create_chart(self, company, abbr):
        self.seed(
            "Account",
            f"Duties and Taxes - {abbr}",
            company=company,
            account_type="Tax",
            is_group=1,
            lft=30,
        )
        self.seed(
            "Account",
            f"Cash - {abbr}",
            company=company,
            account_type="Cash",
            is_group=0,
            lft=20,
        )
        self.records["Company"][company]["default_cash_account"] = f"Cash - {abbr}"

    def modules(self):
        """Return the ``sys.modules`` entries that make this object ``frappe``.

        Returns:
            Module name to module, for ``patch.dict(sys.modules, ...)``.
        """
        country_info = ModuleType("frappe.geo.country_info")
        country_info.get_country_info = get_country_info
        geo = ModuleType("frappe.geo")
        geo.country_info = country_info
        utils = ModuleType("frappe.utils")
        utils.getdate = lambda: TODAY
        address_template = ModuleType(
            "frappe.contacts.doctype.address_template.address_template"
        )
        address_template.get_default_address_template = lambda: DEFAULT_ADDRESS_TEMPLATE
        regional_setup = ModuleType("erpnext.regional.address_template.setup")
        regional_setup.get_address_templates = lambda: list(
            REGIONAL_ADDRESS_TEMPLATES.items()
        )
        install_fixtures = ModuleType(
            "erpnext.setup.setup_wizard.operations.install_fixtures"
        )
        install_fixtures.read_lines = lambda filename: list(WIZARD_DATA[filename])
        install_fixtures.get_preset_records = preset_records
        setup_wizard = ModuleType("frappe.desk.page.setup_wizard.setup_wizard")
        setup_wizard.make_records = self.make_records
        packages = {
            name: ModuleType(name)
            for name in (
                "frappe.contacts",
                "frappe.contacts.doctype",
                "frappe.contacts.doctype.address_template",
                "frappe.desk",
                "frappe.desk.page",
                "frappe.desk.page.setup_wizard",
                "erpnext",
                "erpnext.regional",
                "erpnext.regional.address_template",
                "erpnext.setup",
                "erpnext.setup.setup_wizard",
                "erpnext.setup.setup_wizard.operations",
            )
        }
        return {
            "frappe": self,
            "frappe.geo": geo,
            "frappe.geo.country_info": country_info,
            "frappe.utils": utils,
            **packages,
            "frappe.contacts.doctype.address_template.address_template": (
                address_template
            ),
            "frappe.desk.page.setup_wizard.setup_wizard": setup_wizard,
            "erpnext.regional.address_template.setup": regional_setup,
            "erpnext.setup.setup_wizard.operations.install_fixtures": (
                install_fixtures
            ),
        }


def run_script(path, frappe, env):
    """Run an apply script against a fake site.

    Args:
        path: the script to run as ``__main__``.
        frappe: the fake site it talks to.
        env: the complete environment the script sees.

    Returns:
        What the script printed.
    """
    out = io.StringIO()
    with (
        patch.dict(os.environ, env, clear=True),
        patch.dict(sys.modules, frappe.modules()),
        redirect_stdout(out),
    ):
        runpy.run_path(str(path), run_name="__main__")
    return out.getvalue()
