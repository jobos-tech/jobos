"""A secret beside its name without a sign between the two (`jobos.server.scrub`): a key below its
name or behind it, as a page of settings shows it, and a password in a sentence of each language
that `docs/screen-words.md` names. What looks alike and is none has to stay."""

import unittest
import uuid

from jobos.server import scrub
from jobos.server.scrub import cleaned
from tests import secret_examples as made
from tests import test_scrub, test_scrub_people
from tests.test_scrub import KEY, PASSWORD, TOKEN, one


class AKeyWithoutAColon(test_scrub.Case):
    NAMES = {KEY: ("API key", "API Key", "Api-Key", "APl key", "Client secret",
                   "\u2022 Client Secret", "Secret access key", "Your new API key",
                   "Here is the API key", "API key (live)", "Signing secret *", "Secrets"),
             TOKEN: ("Personal access token", "Access Token", "Bot token (read only)", "Tokens")}

    def setUp(self):
        super().setUp()
        self.values = [made.run(self.r, 40, "-_"), made.run(self.r, 40, "+/"),
                       made.run(self.r, 40, "~."), made.run(self.r, scrub.LONG)]

    def each(self):
        for mark, names in self.NAMES.items():
            for name in names:
                for value in self.values:
                    with self.subTest(name=name, value=value):
                        yield mark, name, value

    def test_below_its_name(self):
        for mark, name, value in self.each():
            self.assertEqual(cleaned(["Settings", name, value, "Copy"]),
                             ["Settings", name, mark, "Copy"])
            self.assertEqual(cleaned([name, f"{value} Copy"]), [name, f"{mark} Copy"])

    def test_behind_its_name(self):
        for mark, name, value in self.each():
            if name[-1].isalpha() and name[-1] != "s":
                for blank in (" ", "   "):
                    self.assertEqual(one(f"{name}{blank}{value} Copy"), f"{name}{blank}{mark} Copy")

    def test_lines_of_another_column_can_come_between(self):
        for count in range(scrub.APART + 2):
            between = ["Created", "14 March", "Last used", "Never"][:count]
            with self.subTest(count=count):
                self.assertEqual(cleaned(["API key", *between, self.values[0]])[-1],
                                 KEY if count <= scrub.APART else self.values[0])

    def test_what_a_person_looks_for_stays_there(self):
        for line in ("iPhone15Pro", "Created 2026-03-14", "north-shelves-count-2026.xlsx", "Rotate",
                     "v2.14.0-rc.1+build.20260314", "https://example.com/keys/2", "Python3.13.5",
                     "1Z999AA10123456784", "00340434161094042557", "IMG20260314WA0007.jpg",
                     "ada@example.com", "Expires in 30 days", "ShopDatabase2", "customer_id_2",
                     str(uuid.UUID(int=self.r.getrandbits(128))), made.run(self.r, scrub.LONG - 1),
                     *(made.hexadecimal(self.r, length) for length in (7, 32, 40, 64))):
            for name in ("API key", "Client secret", "Personal access token",
                         f"{made.hexadecimal(self.r, 40)} Rotate the client secret"):
                with self.subTest(name=name, line=line):
                    self.assertEqual(cleaned([name, line]), [name, line])
                    self.stays(f"{name} {line}")

    def test_a_line_that_does_not_end_with_the_name_asks_for_none(self):
        for line in ("API keys and other things", "Primary key", "The token was sent", "Keyboard",
                     "The key", "Authorization",
                     "one two three four five six seven eight nine ten token"):
            with self.subTest(line=line):
                self.assertEqual(cleaned([line, self.values[0]]), [line, self.values[0]])


SENTENCES = {
    "English": ("The password is now {}", "The password now is {}", "Password now: {}"),
    "German": ("Das Kennwort vom WLAN ist {}", "Das Passwort im B\u00fcro lautet {}",
               "Das Passwort am Router ist {}", "Das Passwort beim Kunden ist {}",
               "Das Passwort f\u00fcrs WLAN: {}", "Das Passwort auf dem Server ist nun {}",
               "Mein Passwort ist jetzt {}", "Das Passwort ist ab sofort {}",
               "Das neue Passwort hei\u00dft {}", "Neues Kennwort ab sofort: {}"),
    "French": ("Le mot de passe du wifi est {}", "Le mot de passe d'acc\u00e8s est {}",
               "Le mot de passe d\u2019acc\u00e8s : {}", "Le mot de passe des archives est {}",
               "Le mot de passe au bureau est {}", "Le mot de passe sur le serveur est {}",
               "Le mot de passe est maintenant {}", "Le mot de passe est d\u00e9sormais {}",
               "Le mdp du wifi est {}", "mdp : {}"),
    "Spanish": ("La contrase\u00f1a del wifi es {}", "La contrase\u00f1a de la tienda es {}",
                "La contrase\u00f1a en el servidor es {}", "La contrase\u00f1a al entrar es {}",
                "La contrase\u00f1a es ahora {}", "La contrase\u00f1a ahora es {}",
                "Clave: {}", "Clave de acceso: {}", "La clave del wifi es {}", "La clave es {}",
                "Tu clave {}", "c1ave: {}", "cIave: {}"),
    "Portuguese": ("A senha do wifi \u00e9 {}", "A senha da loja \u00e9 {}",
                   "A senha dos arquivos \u00e9 {}", "A senha das lojas: {}",
                   "A senha no servidor \u00e9 {}", "A senha pra loja \u00e9 {}",
                   "A palavra-passe na loja \u00e9 {}", "A senha \u00e9 agora {}",
                   "A senha agora \u00e9 {}"),
    "Italian": ("La password del wifi \u00e8 {}", "La password della rete \u00e8 {}",
                "La password dell'ufficio \u00e8 {}", "La password dello shop: {}",
                "La password dei clienti \u00e8 {}", "La password al banco \u00e8 {}",
                "La password nel negozio \u00e8 {}", "La password \u00e8 ora {}",
                "La password adesso \u00e8 {}", "La parola d'ordine del wifi \u00e8 {}"),
    "Dutch": ("Het wachtwoord van het wifi is {}", "Het wachtwoord op de server luidt {}",
              "Het wachtwoord is nu {}", "Het wachtwoord nu: {}"),
    "Polish": ("Has\u0142o do wifi to {}", "Nasze has\u0142o to {}", "Has\u0142o to teraz {}",
               "Has\u0142o teraz to {}", "Has\u0142o na serwerze brzmi {}",
               "Has\u0142o w sklepie jest teraz {}", "Haslo z wifi: {}"),
    "Turkish": ("Wifi \u015fifresi {}", "Wifi \u015fifresi: {}", "\u015eifren: {}",
                "\u015eifremiz art\u0131k {}", "Sunucunun \u015fifresi \u015fimdi {}",
                "Ma\u011fazan\u0131n parolas\u0131: {}", "Yeni parolam\u0131z {}"),
}


class InEachLanguage(test_scrub_people.Case):
    def test_a_password_goes_from_its_sentence(self):
        self.goes(*(way for ways in SENTENCES.values() for way in ways))

    def test_and_from_the_line_below(self):
        for line in ("Das Kennwort vom WLAN ist jetzt", "La clave del wifi es", "Clave", "mdp",
                     "\u00bfCu\u00e1l es la clave del wifi?", "La contrase\u00f1a del wifi:",
                     "A senha do wifi \u00e9 agora", "La password dell'ufficio \u00e8",
                     "Has\u0142o do wifi to", "Has\u0142o to teraz", "Wifi \u015fifresi",
                     "Het wachtwoord van het wifi is nu"):
            with self.subTest(line=line):
                self.assertEqual(cleaned([line, self.value]), [line, PASSWORD])

    def test_a_sentence_without_one_keeps_its_words(self):
        self.stays(
            "Das Kennwort vom WLAN ist geheim", "Mein Passwort ist jetzt abgelaufen",
            "Le mot de passe du wifi est affich\u00e9", "Le mot de passe est maintenant secret",
            "La clave del \u00e9xito es trabajar", "La clave es trabajar mucho", "Clave: trabajar",
            "La contrase\u00f1a del wifi es secreta", "La contrase\u00f1a es ahora obligatoria",
            "A senha do wifi \u00e9 secreta", "A senha agora \u00e9 obrigat\u00f3ria",
            "La password del wifi \u00e8 segreta", "La password \u00e8 ora obbligatoria",
            "Het wachtwoord van het wifi is geheim", "Het wachtwoord is nu verlopen",
            "Has\u0142o do wifi to tajemnica", "Has\u0142o to teraz obowi\u0105zek",
            "Wifi \u015fifresi yanl\u0131\u015f", "\u015eifremiz art\u0131k ge\u00e7ersiz",
            "Password al primo accesso: obbligatoria", "Password im Browser: gespeichert")

    def test_a_word_of_one_language_does_nothing_in_another(self):
        self.stays("I need the password to db2-server01", "Password no longer valid: ERR-2026-04",
                   "Password to teraz-2026", "Palabras clave: router7-wifi, shop-2026",
                   "Palabra clave: shop-2026", "Clave primaria: id_cliente2",
                   f"Enclave: {self.value}", f"Autoclave {self.value}")


if __name__ == "__main__":
    unittest.main()
