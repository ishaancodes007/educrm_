"""Certificate scripts."""
import pytest
from cryptography import x509

from app import certs


def test_names_and_addresses_in_any_order(tmp_path):
    # As on an office laptop: names first, then the Wi-Fi address, then a public one.
    hosts = ["localhost", "127.0.0.1", "::1", "my-laptop", "192.168.1.7", "203.0.113.5"]
    certs.create_ca(tmp_path, hosts)
    certs.create_server(tmp_path, hosts)
    server = x509.load_pem_x509_certificate((tmp_path / "server.crt").read_bytes())
    names = server.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "my-laptop" in names.get_values_for_type(x509.DNSName)
    ca = x509.load_pem_x509_certificate((tmp_path / "ca.crt").read_bytes())
    permitted = ca.extensions.get_extension_for_class(x509.NameConstraints).value.permitted_subtrees
    assert "203.0.113.5/32" in [str(p.value) for p in permitted]


@pytest.mark.parametrize("name", ["../escape", "has space", "", "x" * 41])
def test_device_name_is_restricted(tmp_path, name):
    certs.create_ca(tmp_path, ["localhost"])
    with pytest.raises(SystemExit):
        certs.create_device(tmp_path, name)


def test_existing_device_certificate_is_not_overwritten(tmp_path):
    certs.create_ca(tmp_path, ["localhost"])
    certs.create_device(tmp_path, "laptop")
    with pytest.raises(SystemExit):
        certs.create_device(tmp_path, "laptop")
