import copy
import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location("digest", Path(__file__).parents[1] / "scripts/resumo_diario.py")
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
NOW = "2026-10-13T00:00:00Z"
EMAIL = "subscriber@example.invalid"


class DigestSourceDedupTests(unittest.TestCase):
    def test_news_source_is_not_repeated_when_summary_already_contains_source(self):
        item = {
            "Titulo": "Conheça Zanara, mascote oficial da Copa do Mundo Feminina 2027",
            "Veiculo": "jornaldaparaiba.com.br",
            "Resumo": "Fonte: jornaldaparaiba.com.br. Descoberta via Google News; URL editorial direta não resolvida automaticamente.",
            "Link": "https://news.google.com/rss/articles/example"
        }
        body = m.digest_body([], [item])
        self.assertEqual(body.count("Fonte: jornaldaparaiba.com.br"), 1)
        self.assertNotIn("Descoberta via Google News", body)
        self.assertNotIn("URL editorial direta não resolvida", body)
        self.assertIn("Leia mais: https://news.google.com/rss/articles/example", body)

    def test_markdown_or_bullet_source_line_is_removed_from_summary(self):
        item = {"Titulo": "Notícia", "Veiculo": "exemplo.com",
                "Resumo": "Resumo editorial.\n- Fonte: [exemplo.com](https://exemplo.com) "}
        body = m.digest_body([], [item])
        self.assertEqual(body.count("Fonte:"), 1)
        self.assertIn("Resumo editorial.", body)

    def test_event_source_is_emitted_once(self):
        item = {"Titulo": "Evento", "Data": "2027-06-24",
                "Observacoes": "Detalhes.\nFonte: exemplo.com",
                "Fonte": "exemplo.com", "Link": "https://exemplo.com/evento"}
        body = m.digest_body([item], [])
        self.assertEqual(body.count("Fonte: exemplo.com"), 1)


if __name__ == "__main__":
    unittest.main()
