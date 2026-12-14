import pytest

from modules.core.api import Adapter


def test_adapter_without_fake_cannot_be_defined():
    with pytest.raises(TypeError, match="no fake"):

        class Broken(Adapter):
            name = "broken"


def test_adapter_without_a_name_cannot_be_defined():
    with pytest.raises(TypeError, match="needs a `name`"):

        class Nameless(Adapter):
            @classmethod
            def fake(cls):
                return cls()


def test_build_gives_the_fake_when_fakes_are_on_and_the_real_one_otherwise(settings):
    class Mailer(Adapter):
        name = "mailer"

        @classmethod
        def fake(cls):
            return FakeMailer()

    class FakeMailer(Mailer):
        pass

    settings.ADAPTERS_FAKE = True
    assert isinstance(Mailer.build(), FakeMailer)
    settings.ADAPTERS_FAKE = False
    assert type(Mailer.build()) is Mailer


def test_an_adapter_subclass_inherits_its_parents_fake():
    class Base(Adapter):
        name = "base"

        @classmethod
        def fake(cls):
            return cls()

    class Child(Base):
        name = "child"

    assert Child.fake() is not None


def test_the_test_settings_use_fakes(settings):
    assert settings.ADAPTERS_FAKE is True
