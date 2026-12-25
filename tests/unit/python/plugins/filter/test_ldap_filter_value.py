# covers: plugins/filter/ldap/filter_value.py
import unittest

from plugins.filter.ldap.filter_value import FilterModule, ldap_filter_value


class TestLdapFilterValue(unittest.TestCase):
    def test_a_plain_dn_stays_as_it_is(self):
        dn = "cn=web-app-example-user,ou=roles,dc=example,dc=org"
        self.assertEqual(ldap_filter_value(dn), dn)

    def test_every_reserved_character_becomes_its_hex_escape(self):
        self.assertEqual(ldap_filter_value("a*b(c)d\\e\0"), r"a\2ab\28c\29d\5ce\00")

    def test_a_value_cannot_open_a_second_filter(self):
        self.assertEqual(ldap_filter_value("x)(uid=*"), r"x\29\28uid=\2a")

    def test_the_filter_is_registered(self):
        self.assertIs(FilterModule().filters()["ldap_filter_value"], ldap_filter_value)


if __name__ == "__main__":
    unittest.main()
