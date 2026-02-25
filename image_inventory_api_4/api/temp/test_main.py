import os
import sys
import importlib
import base64
import xml.etree.ElementTree as ET
import types

import pytest


def import_main_with_env(env: dict):
    """
    Ensure required env vars are present before importing app.main so module-level
    validations don't raise on import. Returns the imported module.
    """
    for k, v in env.items():
        os.environ[k] = v
    # If already imported, reload to pick up env changes
    if "app.main" in sys.modules:
        return importlib.reload(sys.modules["app.main"])
    return importlib.import_module("app.main")


def test_build_soap_xml_minimal():
    # Provide AML_ENDPOINT_URL + AML_ENDPOINT_KEY to satisfy import-time checks
    main = import_main_with_env({"AML_ENDPOINT_URL": "https://example.test/aml", "AML_ENDPOINT_KEY": "envkey"})

    sample_b64 = base64.b64encode(b"hello").decode("utf-8")
    xml_bytes = main.build_soap_xml(
        file_name="f.png",
        file_size=5,
        content_type_value="image/png",
        file_b64=sample_b64,
    )

    root = ET.fromstring(xml_bytes)
    ns_temp = main.NS_TEMP

    # Assert required fields exist and have expected values
    assert root.find(f".//{{{ns_temp}}}FileName").text == "f.png"
    assert root.find(f".//{{{ns_temp}}}FileSize").text == "5"
    assert root.find(f".//{{{ns_temp}}}ContentType").text == "image/png"

    file_data_elem = root.find(f".//{{{ns_temp}}}FileData")
    assert file_data_elem is not None
    # xsi:type attribute should be present (namespace-aware)
    xsi_type = file_data_elem.get(f"{{{main.NS_XSI}}}type")
    assert xsi_type == "xsd:base64Binary"
    assert file_data_elem.text == sample_b64


def test_build_soap_xml_with_metadata_entries():
    main = import_main_with_env({"AML_ENDPOINT_URL": "https://example.test/aml", "AML_ENDPOINT_KEY": "envkey"})

    sample_b64 = base64.b64encode(b"abc").decode("utf-8")
    metadata = [{"Key": "k1", "Value": "v1"}, {"Key": "k2", "Value": "v2"}]

    xml_bytes = main.build_soap_xml(
        file_name="file.txt",
        file_size=3,
        content_type_value="text/plain",
        file_b64=sample_b64,
        metadata_entries=metadata,
    )

    root = ET.fromstring(xml_bytes)
    ns_temp = main.NS_TEMP

    entries = root.findall(f".//{{{ns_temp}}}MetaDataEntry")
    assert len(entries) == 2
    # Verify first entry key/value
    assert entries[0].find(f"{{{ns_temp}}}Key").text == "k1"
    assert entries[0].find(f"{{{ns_temp}}}Value").text == "v1"


def test_build_headers_uses_cached_key(monkeypatch):
    # Ensure module imports with env key so module-level checks pass
    main = import_main_with_env({"AML_ENDPOINT_URL": "https://example.test/aml", "AML_ENDPOINT_KEY": "envkey"})

    # Force a cached key and call build_headers
    main._cached_aml_key = "cached-123"
    headers = main.build_headers()
    assert headers["Authorization"] == "Bearer cached-123"
    assert headers["Content-Type"] == main.AML_SOAP_CONTENT_TYPE
    assert headers["SOAPAction"] == main.AML_SOAP_ACTION


def test_build_headers_raises_when_no_key_and_kv_unavailable(monkeypatch):
    # Import module with no env key and then simulate KV missing
    # Remove env key if present
    if "AML_ENDPOINT_KEY" in os.environ:
        del os.environ["AML_ENDPOINT_KEY"]
    main = import_main_with_env({"AML_ENDPOINT_URL": "https://example.test/aml"})

    # Ensure no cached key
    main._cached_aml_key = None

    # Simulate Key Vault not available
    monkeypatch.setattr(main, "AZURE_KV_AVAILABLE", False)

    with pytest.raises(main.HTTPException) as excinfo:
        main.build_headers()
    assert excinfo.value.status_code == 503


def test_try_get_aml_key_from_kv_returns_none_if_not_available(monkeypatch):
    main = import_main_with_env({"AML_ENDPOINT_URL": "https://example.test/aml", "AML_ENDPOINT_KEY": "envkey"})
    monkeypatch.setattr(main, "AZURE_KV_AVAILABLE", False)
    assert main.try_get_aml_key_from_kv() is None


def test_try_get_aml_key_from_kv_success(monkeypatch):
    # Prepare env so import is happy
    env = {
        "AML_ENDPOINT_URL": "https://example.test/aml",
        # intentionally no AML_ENDPOINT_KEY so code will try Key Vault
    }
    # Set placeholder KEYVAULT_URL and KV_SECRET_NAME on module AFTER import
    main = import_main_with_env(env)

    # Simulate that azure packages are available
    monkeypatch.setattr(main, "AZURE_KV_AVAILABLE", True)

    # Provide dummy DefaultAzureCredential (constructor not used)
    class DummyCred:
        pass

    def dummy_default_cred():
        return DummyCred()

    monkeypatch.setattr(main, "DefaultAzureCredential", dummy_default_cred)

    # Dummy Secret object with .value attribute
    class DummySecret:
        def __init__(self, value):
            self.value = value

    # Dummy SecretClient that returns DummySecret when get_secret called
    class DummySecretClient:
        def __init__(self, vault_url, credential):
            # verify that vault_url looks like a vault URL used by the code
            assert "vault.azure.net" in vault_url or vault_url.startswith("https://")
        def get_secret(self, name):
            assert name == "my-secret-name"
            return DummySecret("super-secret-value")

    monkeypatch.setattr(main, "SecretClient", DummySecretClient)

    # Ensure module has KV config variables that try_get_aml_key_from_kv expects
    main.KEYVAULT_URL = "https://myvault.vault.azure.net"
    main.KV_SECRET_NAME = "my-secret-name"

    val = main.try_get_aml_key_from_kv()
    assert val == "super-secret-value"