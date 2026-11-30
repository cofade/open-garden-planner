"""Tests for internationalization (i18n) infrastructure."""

import xml.etree.ElementTree as ET
from typing import Any

import pytest
from PyQt6.QtCore import QTranslator

from open_garden_planner.core.i18n import _TRANSLATIONS_DIR, SUPPORTED_LANGUAGES, load_translator
from open_garden_planner.core.object_types import ObjectType, get_translated_display_name


@pytest.mark.parametrize(
    ("language", "marigold", "geranium", "pot_marigold"),
    [
        ("de", "Studentenblume", "Geranie", "Ringelblume"),
        ("es", "Tagete", "Geranio", "Maravilla (caléndula)"),
        ("ru", "Бархатцы", "Пеларгония", "Календула"),
        ("fr", "Œillet d’Inde", "Géranium", "Souci"),
    ],
)
def test_gallery_names_distinguish_tagetes_calendula_and_pelargonium(
    qtbot, language, marigold, geranium, pot_marigold
) -> None:
    translator = QTranslator()
    assert translator.load(str(_TRANSLATIONS_DIR / f"open_garden_planner_{language}.qm"))
    for source, expected in (("Marigold", marigold), ("Geranium", geranium),
                             ("Pot Marigold", pot_marigold)):
        assert translator.translate("GalleryData", source) == expected


class TestSupportedLanguages:
    """Tests for the supported languages configuration."""

    def test_contains_english(self, qtbot) -> None:
        assert "en" in SUPPORTED_LANGUAGES

    def test_contains_german(self, qtbot) -> None:
        assert "de" in SUPPORTED_LANGUAGES

    def test_contains_spanish(self, qtbot) -> None:
        assert "es" in SUPPORTED_LANGUAGES

    def test_english_native_name(self, qtbot) -> None:
        assert SUPPORTED_LANGUAGES["en"] == "English"

    def test_german_native_name(self, qtbot) -> None:
        assert SUPPORTED_LANGUAGES["de"] == "Deutsch"

    def test_contains_russian(self, qtbot) -> None:
        assert "ru" in SUPPORTED_LANGUAGES

    def test_contains_french(self, qtbot) -> None:
        assert "fr" in SUPPORTED_LANGUAGES

    def test_spanish_native_name(self, qtbot) -> None:
        assert SUPPORTED_LANGUAGES["es"] == "Español"

    def test_russian_native_name(self, qtbot) -> None:
        assert SUPPORTED_LANGUAGES["ru"] == "Русский"

    def test_french_native_name(self, qtbot) -> None:
        assert SUPPORTED_LANGUAGES["fr"] == "Français"

    def test_at_least_three_languages(self, qtbot) -> None:
        assert len(SUPPORTED_LANGUAGES) >= 3


class TestTranslationFiles:
    """Tests for the existence of translation files."""

    @pytest.mark.slow_ok(reason=(
        "runs scripts/check_translations.check over the real tree: an AST inventory of "
        "every source module, all five .ts catalogs and their compiled lookups"
    ))
    @pytest.mark.guard
    def test_registered_languages_cover_current_source_and_binary(self, qtbot) -> None:
        """Both new UI keys and newly registered locales must pass the same gate."""
        from pathlib import Path

        from scripts.check_translations import check

        assert not (errors := check(Path(__file__).resolve().parents[2])), "\n".join(errors)

    def test_translations_directory_exists(self, qtbot) -> None:
        assert _TRANSLATIONS_DIR.is_dir()

    def test_german_ts_file_exists(self, qtbot) -> None:
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_de.ts"
        assert ts_file.exists(), f"German .ts file not found at {ts_file}"

    def test_english_ts_file_exists(self, qtbot) -> None:
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_en.ts"
        assert ts_file.exists(), f"English .ts file not found at {ts_file}"

    def test_spanish_ts_file_exists(self, qtbot) -> None:
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_es.ts"
        assert ts_file.exists(), f"Spanish .ts file not found at {ts_file}"

    def test_german_qm_file_exists(self, qtbot) -> None:
        qm_file = _TRANSLATIONS_DIR / "open_garden_planner_de.qm"
        assert qm_file.exists(), f"German .qm file not found at {qm_file}"

    def test_english_qm_file_exists(self, qtbot) -> None:
        qm_file = _TRANSLATIONS_DIR / "open_garden_planner_en.qm"
        assert qm_file.exists(), f"English .qm file not found at {qm_file}"

    def test_spanish_qm_file_exists(self, qtbot) -> None:
        qm_file = _TRANSLATIONS_DIR / "open_garden_planner_es.qm"
        assert qm_file.exists(), f"Spanish .qm file not found at {qm_file}"

    def test_russian_ts_file_exists(self, qtbot) -> None:
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_ru.ts"
        assert ts_file.exists(), f"Russian .ts file not found at {ts_file}"

    def test_russian_qm_file_exists(self, qtbot) -> None:
        qm_file = _TRANSLATIONS_DIR / "open_garden_planner_ru.qm"
        assert qm_file.exists(), f"Russian .qm file not found at {qm_file}"

    def test_french_ts_file_exists(self, qtbot) -> None:
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_fr.ts"
        assert ts_file.exists(), f"French .ts file not found at {ts_file}"

    def test_french_qm_file_exists(self, qtbot) -> None:
        qm_file = _TRANSLATIONS_DIR / "open_garden_planner_fr.qm"
        assert qm_file.exists(), f"French .qm file not found at {qm_file}"

    def test_german_ts_has_no_unfinished(self, qtbot) -> None:
        """All translations in the German .ts file should be complete."""
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_de.ts"
        content = ts_file.read_text(encoding="utf-8")
        assert 'type="unfinished"' not in content, (
            "German .ts file contains unfinished translations"
        )

    def test_spanish_ts_has_no_unfinished(self, qtbot) -> None:
        """All translations in the Spanish .ts file should be complete."""
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_es.ts"
        content = ts_file.read_text(encoding="utf-8")
        assert 'type="unfinished"' not in content, (
            "Spanish .ts file contains unfinished translations"
        )

    def test_russian_ts_has_no_unfinished(self, qtbot) -> None:
        """All translations in the Russian .ts file should be complete."""
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_ru.ts"
        content = ts_file.read_text(encoding="utf-8")
        assert 'type="unfinished"' not in content, (
            "Russian .ts file contains unfinished translations"
        )

    def test_russian_units_preferences_match_their_canonical_record(self, qtbot) -> None:
        """Russian has no fill script, so ``scripts.translations_units_prefs.RU``
        is its record; the shipped .ts must not drift from it (#986/#907)."""
        from scripts.translations_units_prefs import RU

        root = ET.parse(_TRANSLATIONS_DIR / "open_garden_planner_ru.ts").getroot()
        messages: dict[tuple[str, str], str] = {}
        for context in root.findall("context"):
            context_name = context.findtext("name") or ""
            for message in context.findall("message"):
                source = message.find("source")
                target = message.find("translation")
                if source is not None and target is not None:
                    messages[(context_name, source.text or "")] = target.text or ""
        drift = [
            (context, source, messages.get((context, source)), target)
            for context, entries in RU.items()
            for source, target in entries.items()
            if messages.get((context, source)) != target
        ]
        assert not drift, f"Russian .ts drifted from its record: {drift}"

    def test_french_ts_has_no_unfinished(self, qtbot) -> None:
        """All translations in the French .ts file should be complete."""
        ts_file = _TRANSLATIONS_DIR / "open_garden_planner_fr.ts"
        content = ts_file.read_text(encoding="utf-8")
        assert 'type="unfinished"' not in content, (
            "French .ts file contains unfinished translations"
        )


class TestLoadTranslator:
    """Tests for the load_translator function."""

    def test_english_returns_true(self, qtbot) -> None:
        """English is the source language — no translator needed, should return True."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        result = load_translator(app, "en")
        assert result is True

    def test_german_returns_true(self, qtbot) -> None:
        """German .qm file exists — should load successfully and return True."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        result = load_translator(app, "de")
        assert result is True
        # Clean up: restore to English
        load_translator(app, "en")

    def test_spanish_returns_true(self, qtbot) -> None:
        """Spanish .qm file exists — should load successfully and return True."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        result = load_translator(app, "es")
        assert result is True
        # Clean up: restore to English
        load_translator(app, "en")

    def test_russian_returns_true(self, qtbot) -> None:
        """Russian .qm file exists — should load successfully and return True."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        result = load_translator(app, "ru")
        assert result is True
        # Clean up: restore to English
        load_translator(app, "en")

    def test_french_returns_true(self, qtbot) -> None:
        """French .qm file exists — should load successfully and return True."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        result = load_translator(app, "fr")
        assert result is True
        # Clean up: restore to English
        load_translator(app, "en")

    def test_unknown_language_returns_false(self, qtbot) -> None:
        """An unsupported language with no .qm file should return False."""
        from PyQt6.QtWidgets import QApplication

        app = QApplication.instance()
        result = load_translator(app, "xx")
        assert result is False
        # Clean up: restore to English
        load_translator(app, "en")


class TestSettingsLanguage:
    """Tests for the language setting in AppSettings."""

    def test_default_language_is_english(self, qtbot) -> None:
        from open_garden_planner.app.settings import AppSettings

        settings = AppSettings()
        # Default should be English
        assert settings.DEFAULT_LANGUAGE == "en"

    def test_language_property_getter(self, qtbot) -> None:
        from open_garden_planner.app.settings import AppSettings

        settings = AppSettings()
        lang = settings.language
        assert isinstance(lang, str)
        assert len(lang) >= 2

    def test_language_property_setter(self, qtbot) -> None:
        from open_garden_planner.app.settings import AppSettings

        settings = AppSettings()
        original = settings.language
        try:
            settings.language = "de"
            assert settings.language == "de"
            settings.language = "en"
            assert settings.language == "en"
        finally:
            # Restore original
            settings.language = original


class TestTranslatedDisplayNames:
    """Tests for translated display names of ObjectTypes."""

    def test_all_object_types_have_display_name(self, qtbot) -> None:
        """Every ObjectType should return a non-empty translated display name."""
        for obj_type in ObjectType:
            name = get_translated_display_name(obj_type)
            assert isinstance(name, str), f"{obj_type} returned non-string"
            assert len(name) > 0, f"{obj_type} returned empty display name"

    def test_display_names_are_unique(self, qtbot) -> None:
        """Each ObjectType should have a unique display name."""
        names = [get_translated_display_name(t) for t in ObjectType]
        assert len(names) == len(set(names)), "Duplicate display names found"

    def test_house_display_name(self, qtbot) -> None:
        """Spot-check: House should return 'House' in English (no translator loaded)."""
        name = get_translated_display_name(ObjectType.HOUSE)
        assert name == "House"


@pytest.mark.guard
class TestNoHardcodedEnglish:
    """Catch user-visible English strings that bypass tr() / QT_TR_NOOP.

    The existing ``test_german_ts_has_no_unfinished`` only sees strings already
    in the ``.ts`` file. Strings hardcoded in f-strings or dict literals that
    never reach pylupdate6 stay English in every locale and slip past that
    check. This test greps the source tree for a curated list of phrases that
    were observed shipping un-translated; the list grows whenever a new
    leakage is found in user testing.

    Each entry MUST appear inside a ``tr()``, ``QT_TR_NOOP()``,
    ``QCoreApplication.translate(...)``, or ``self.tr(...)`` call. Hits
    elsewhere fail the test and force the developer to wrap the string.
    """

    # Curated list of phrases known to leak past tr() in this codebase.
    # Add new entries here every time a user-visible English string is
    # discovered in a non-English locale.
    SUSPICIOUS_PHRASES = [
        " overlaps ",                 # succession overlap warning (US-12.8)
        ": antagonist",               # succession overlap warning (US-12.8)
        '"Early Spring"',             # _SEGMENT_LABELS (US-12.8)
        '"Late Spring"',
        '"Plan Anbaufolge',           # German hardcoded source — must be English (US-12.8)
        "Plan Anbaufolge",
    ]

    # File-level allowlist is intentionally minimal — broad allowlisting
    # neuters the test in the very file the strings live in. Per-line
    # exemption via a trailing ``# i18n-source`` comment is preferred for
    # source-of-truth dict literals that are translated at lookup time.
    ALLOWED_FILES = (
        "fill_translations.py",      # translation registry — defines the strings
        "test_i18n.py",              # this test file
    )

    def test_no_hardcoded_english_in_src(self, qtbot) -> None:
        from pathlib import Path

        from tests import source_index

        root = Path(__file__).resolve().parents[2] / "src"
        offenders: list[str] = []
        for path in source_index.files("src"):
            if path.name in self.ALLOWED_FILES:
                continue
            for lineno, raw_line in enumerate(
                source_index.text(path).splitlines(), start=1
            ):
                # Skip pure comment lines (false positives like "# Check overlaps").
                stripped = raw_line.lstrip()
                if stripped.startswith("#"):
                    continue
                # Per-line escape for source-of-truth literals translated
                # elsewhere (e.g. _SEGMENT_LABELS dict consumed by
                # _segment_label() which calls QCoreApplication.translate).
                if "i18n-source" in raw_line:
                    continue
                for phrase in self.SUSPICIOUS_PHRASES:
                    if phrase not in raw_line:
                        continue
                    # Require the match to be inside a string literal — guards
                    # against in-line comments and variable names that happen
                    # to share a substring.
                    if not _phrase_is_in_string_literal(raw_line, phrase):
                        continue
                    # Also accept if the line itself routes through tr() etc.
                    if any(t in raw_line for t in ("tr(", "QT_TR_NOOP", "translate(")):
                        continue
                    offenders.append(
                        f"{path.relative_to(root)}:{lineno}: {phrase!r} → {raw_line.strip()}"
                    )
        assert not offenders, (
            "Suspicious un-translated phrases found in source. Wrap with "
            "tr() / QT_TR_NOOP / QCoreApplication.translate(), add an "
            "``# i18n-source`` per-line escape if it is a source-of-truth "
            "literal translated elsewhere, or add the file to ALLOWED_FILES "
            "if it is a registry:\n  "
            + "\n  ".join(offenders)
        )


class TestTranslationRegistry:
    """The fill_translations.py registry must not shadow its own contexts.

    Python keeps only the last block when a dict literal repeats a key, so a
    duplicated context silently drops every string in the earlier block from
    the effective registry. ``ruff`` F601 sees this, but only when it is run on
    ``scripts/`` (it was not, before issue #393). This test parses the literal
    with ``ast`` so the invariant is checked even if the lint scope changes.
    """

    @pytest.mark.guard
    @pytest.mark.parametrize(
        "rel_path",
        [
            "scripts/fill_translations.py",
            "scripts/translations_es/commands_services.py",
            "scripts/translations_es/objects_gallery.py",
            "scripts/translations_es/canvas_tools.py",
            "scripts/translations_es/panels.py",
            "scripts/translations_es/dialogs.py",
            "scripts/translations_es/app_menus.py",
        ],
    )
    def test_translations_literal_has_unique_top_level_keys(
        self, rel_path: str, qtbot: Any
    ) -> None:
        import ast
        from pathlib import Path

        path = Path(__file__).resolve().parents[2] / rel_path
        tree = ast.parse(path.read_text(encoding="utf-8"))

        target = None
        for node in tree.body:
            if (
                isinstance(node, ast.Assign)
                and any(
                    isinstance(t, ast.Name) and t.id == "TRANSLATIONS"
                    for t in node.targets
                )
            ) or (
                isinstance(node, ast.AnnAssign)
                and isinstance(node.target, ast.Name)
                and node.target.id == "TRANSLATIONS"
            ):
                target = node.value
        assert isinstance(target, ast.Dict), (
            f"TRANSLATIONS in {rel_path} is not a dict literal — the registry must stay a single "
            "literal for this uniqueness check to mean anything"
        )

        seen: dict[str, int] = {}
        duplicates: list[str] = []
        for key in target.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                if key.value in seen:
                    duplicates.append(
                        f"{key.value!r} (lines {seen[key.value]} and {key.lineno})"
                    )
                else:
                    seen[key.value] = key.lineno
        assert not duplicates, (
            f"Duplicate top-level context keys in {rel_path} shadow earlier translation blocks:\n  "
            + "\n  ".join(duplicates)
        )

    def test_german_ts_has_pdf_journal_strings(self, qtbot) -> None:
        """The five PDF 'Garden Notes' strings must reach the German .ts.

        They lived only in a shadowed ``PdfReportService`` block, so the
        opt-in journal-notes PDF page printed them in English (issue #393).
        """
        content = (
            _TRANSLATIONS_DIR / "open_garden_planner_de.ts"
        ).read_text(encoding="utf-8")
        for source in (
            "Garden Notes",
            "No journal notes recorded.",
            "(no date)",
            "(empty)",
            "(photo: {filename})",
        ):
            assert f"<source>{source}</source>" in content, (
                f"{source!r} is missing from the German .ts — the PdfReportService "
                "block may be shadowed again"
            )


def _phrase_is_in_string_literal(line: str, phrase: str) -> bool:
    """Return True if ``phrase`` appears inside a quoted string on ``line``.

    Cheap heuristic: locate the phrase and require an unescaped quote
    character (``"`` or ``'``) to appear both before and after it on the
    same line. Good enough for the curated phrase list — pathological cases
    (multi-line strings, escapes) can be added to ALLOWED_FILES.
    """
    idx = line.find(phrase)
    if idx == -1:
        return False
    before = line[:idx]
    after = line[idx + len(phrase):]
    has_quote_before = any(q in before for q in ('"', "'"))
    has_quote_after = any(q in after for q in ('"', "'"))
    return has_quote_before and has_quote_after


class TestWeatherForecastWeekdayTranslation:
    """Issue #702: weather forecast cards must show weekday names in the UI language."""

    def test_forecast_cell_weekday_name_follows_language(self, qtbot) -> None:
        from PyQt6.QtWidgets import QApplication

        from open_garden_planner.core.i18n import load_translator
        from open_garden_planner.services.weather_service import DayForecast
        from open_garden_planner.ui.widgets.weather_widget import _DayCell

        app = QApplication.instance()
        cell = _DayCell()
        qtbot.addWidget(cell)

        # 2026-11-02 is Monday (isoweekday 1)
        mock_day = DayForecast(
            date="2026-11-02",
            weathercode=0,
            max_c=18.0,
            min_c=8.0,
            precipitation_mm=0.0,
        )

        try:
            # German: "Mo."
            load_translator(app, "de")
            cell.set_day(mock_day)
            assert cell._day_lbl.text() == "Mo."

            # Spanish: starts with "lun"
            load_translator(app, "es")
            cell.set_day(mock_day)
            assert cell._day_lbl.text().lower().startswith("lun")

            # English: "Mon"
            load_translator(app, "en")
            cell.set_day(mock_day)
            assert cell._day_lbl.text() == "Mon"
        finally:
            load_translator(app, "en")
