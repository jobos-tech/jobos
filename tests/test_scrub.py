"""What is left out of the words of a screen (`jobos.server.scrub`): each form as its maker writes
it and as a recognizer misreads it, what has to stay, that a second pass changes nothing, and that
no line takes long. The examples are made at run time (`tests.secret_examples`)."""

import random
import re
import string
import time
import unittest
import uuid
from unittest import mock

from jobos.server import scrub
from jobos.server.scrub import cleaned
from tests import secret_examples as made

KEY, TOKEN, PASSWORD = "[key left out]", "[token left out]", "[password left out]"
CARD, ACCOUNT, VARIABLE = ("[card number left out]", "[account number left out]",
                           "[variable left out]")


def one(line: str, known=()) -> str:
    [found] = cleaned([line], known)
    return found


class Case(unittest.TestCase):
    def setUp(self):
        self.r = random.Random(self.id())

    def stays(self, *lines: str) -> None:
        """No line changes, whether it stands alone or with the others."""
        for line in lines:
            with self.subTest(line=line):
                self.assertEqual(one(line), line)
        self.assertEqual(cleaned(lines), list(lines))


class Keys(Case):
    def test_there_is_an_example_for_every_beginning(self):
        begins = [begin for key in scrub._KEYS for begin in key.begins.split("|")]
        self.assertEqual(sorted(begins), sorted([*made.keys(self.r), "eyJ"]))

    def test_the_words_around_a_key_stay(self):
        for begins, key in made.keys(self.r).items():
            for before, after in (("", ""), ("Copy it now: ", " (active)"), ('key = "', '",'),
                                  ("- ", ""), ("curl -u ", ": https://example.com"), ("(", ")"),
                                  ("https://example.com/?a=1&k=", "&b=2"), ("", ". Then go on.")):
                with self.subTest(begins=begins, before=before, after=after):
                    self.assertEqual(one(before + key + after), before + KEY + after)

    def test_two_keys_in_a_line_are_two(self):
        keys = made.keys(self.r)
        self.assertEqual(one(f"{keys['npm_']} and {keys['ghp_']}"), f"{KEY} and {KEY}")

    def test_what_a_recognizer_makes_of_the_signs_does_not_hide_a_key(self):
        for misread in ("O0", "0O", "lI", "Il", "l1", "1l", "Q0"):
            for begins, key in made.keys(self.r).items():
                # The identifiers of AWS have capitals and digits alone, and `l` for `I` or `1`.
                if key.startswith("A") and misread[1] == "0" and misread[0] == "1":
                    continue
                with self.subTest(begins=begins, misread=misread):
                    self.assertEqual(one(f"key {key.replace(*misread)} end"), f"key {KEY} end")

    def test_an_underscore_can_be_read_as_a_blank_or_as_a_period(self):
        for begins, key in made.keys(self.r).items():
            for misread in ("_ ", " ", "."):
                with self.subTest(begins=begins, misread=misread):
                    first = begins.replace("_", misread) + key[len(begins):]
                    self.assertEqual(one(f"key: {first} end"), f"key: {KEY} end")

    def test_a_sign_in_the_middle_that_is_none_of_a_key_does_not_end_it(self):
        key = made.keys(self.r)["ghp_"]
        long = made.keys(self.r)["sk-proj-"]
        for misread in " .\u00d7~":
            with self.subTest(misread=misread):
                self.assertEqual(one(f"{key[:20]}{misread}{key[21:]} end"), f"{KEY} end")
                self.assertEqual(one(f"{long[:60]}{misread}{long[61:]} end"), f"{KEY} end")

    def test_a_beginning_alone_is_no_key(self):
        self.stays(*(f"It begins with {begins} and has more signs" for begins in
                     made.keys(self.r)))
        self.stays("npm_config_registry=https://registry.example.com npm_lifecycle_event",
                   "from huggingface_hub import hf_hub_download, hf_transfer_is_enabled",
                   "sk-loading-indicator", "sk-" + "translations-of-the-public-pages.json",
                   "pypi-" + "publish-the-release-of-a-package-to-the-index-2026-version.yml",
                   "ASIAPACIFICHEADQUARTERSBUILDING ASIA AKIA AQ.", "task-3f2a disk-usage risk-9",
                   "AQ." + "the-answers-to-the-questions-about-the-count-of-2026")

    def test_a_beginning_inside_of_a_word_is_none(self):
        key = made.keys(self.r)["AKIA"]
        self.stays(f"X{key}", f"{key}{key}", f"{key}abc")

    def test_a_signed_token_has_three_parts(self):
        token = made.signed_token(self.r)
        self.assertEqual(one(f"session={token}; path=/"), f"session={TOKEN}; path=/")
        self.assertEqual(one(token.replace("O", "0").replace("l", "I")), TOKEN)
        # The first part alone is an object in base64, as addresses of pages have them.
        self.stays(f"https://example.com/?state={token.split('.')[0]}")

    def test_the_new_token_of_an_app_holds_a_signed_one(self):
        self.assertEqual(one(f"gh{'s_'}1234567_{made.signed_token(self.r)} end"), f"{KEY} end")


class CutInTwo(Case):
    def test_a_key_goes_on_in_the_next_line(self):
        for begins, key in {**made.keys(self.r), "eyJ": made.signed_token(self.r)}.items():
            mark = TOKEN if begins == "eyJ" else KEY
            for at in range(len(begins) + 1, len(key) - 8, 1 + len(key) // 40):
                if begins == "xapp-" and (at < 8 or len(key) - at in (32, 36, 40, 64)):
                    continue        # what is left looks like an identifier or the hash of a file
                with self.subTest(begins=begins, at=at, of=len(key)):
                    self.assertEqual(cleaned([f"new: {key[:at]}", f"{key[at:]} (active)"]),
                                     [f"new: {mark}", f"{mark} (active)"])

    def test_a_signed_token_that_is_cut_behind_a_period(self):
        token = made.signed_token(self.r)
        for at in (token.index(".") + 1, token.rindex(".") + 1):
            self.assertEqual(cleaned([token[:at], token[at:]]), [TOKEN, TOKEN])

    def test_a_short_rest_counts_where_what_stands_before_it_is_no_key_without_it(self):
        key = made.keys(self.r)["npm_"]
        self.assertEqual(cleaned([f"new: {key[:-6]}", f"{key[-6:]} (active)"]),
                         [f"new: {KEY}", f"{KEY} (active)"])

    def test_two_parts_that_are_no_key_together_stay(self):
        key = made.keys(self.r)["AKIA"]
        self.stays(key[:8], f"{key[8:]}2345")
        self.assertEqual(cleaned(["eyJabcdefgh", made.run(self.r, 20)])[0], "eyJabcdefgh")

    def test_a_long_one_goes_on_for_many_lines(self):
        key = made.keys(self.r)["sk-ant-"] + made.run(self.r, 300)
        lines = [key[at:at + 60] for at in range(0, len(key), 60)]
        self.assertEqual(cleaned([*lines, "Done."]), [KEY] * len(lines) + ["Done."])

    def test_what_stands_beside_the_window_can_come_in_between(self):
        key = made.keys(self.r)["sk-proj-"]
        lines = [f"$ echo {key[:60]}", "Total 1,284.50", "Notes", "12", key[60:],
                 "north-shelves-count.md"]
        self.assertEqual(cleaned(lines), [f"$ echo {KEY}", *lines[1:4], KEY, lines[5]])
        # After three such lines it is over: whatever comes then has no beginning of its own.
        far = [*lines[:4], "Mail", lines[4]]
        self.assertEqual(cleaned(far), [f"$ echo {KEY}", *far[1:]])

    def test_a_key_that_ends_within_its_line_goes_on_nowhere(self):
        key = made.keys(self.r)["sk-proj-"]
        rest = made.run(self.r, 30)
        self.assertEqual(cleaned([f"{key} (active)", rest]), [f"{KEY} (active)", rest])

    def test_what_a_person_looks_for_stays_behind_a_key(self):
        key = made.keys(self.r)["sk-proj-"]
        for line in (made.hexadecimal(self.r, 40), f"{made.hexadecimal(self.r, 7)} Repair it",
                     str(uuid.UUID(int=self.r.getrandbits(128))), "20260314T101705Z",
                     "IMG_20260314_101705.jpg", "2026-03-14-Report-of-the-week.docx",
                     "Repair the count", "JavaScript", "4500123456", "Python3.13.5",
                     f"id={made.run(self.r, 20)}", f"{made.run(self.r, 20)}: yes"):
            for before in (key, key[:12], made.keys(self.r)["xapp-"][:50]):
                with self.subTest(line=line, before=len(before)):
                    self.assertEqual(cleaned([before, line])[1], line)

    def test_a_rest_of_a_few_signs_stays(self):
        key = made.keys(self.r)["sk-proj-"]
        self.assertEqual(cleaned([key[:-7], key[-7:]]), [KEY, key[-7:]])


class PrivateKeys(Case):
    def test_the_lines_of_the_block_go_and_the_two_around_them_stay(self):
        for kind in ("", "RSA ", "EC ", "OPENSSH ", "ENCRYPTED "):
            first, *lines, last = made.private_key(self.r, kind=kind)
            with self.subTest(kind=kind):
                self.assertEqual(cleaned(["$ cat key.pem", first, *lines, last, "$ exit"]),
                                 ["$ cat key.pem", first, *[KEY] * len(lines), last, "$ exit"])

    def test_the_two_lines_around_it_as_a_recognizer_gives_them(self):
        first, *lines, last = made.private_key(self.r)
        for begins, ends in ((first[4:-3], last[4:-5]), (first[:-5], last[2:]),
                             (first.replace("I", "l"), last.replace("I", "1"))):
            with self.subTest(begins=begins, ends=ends):
                self.assertEqual(cleaned([begins, *lines, ends]),
                                 [begins, *[KEY] * len(lines), ends])

    def test_an_editor_numbers_its_lines(self):
        first, *lines, last = made.private_key(self.r)
        shown, expected = ["1", first], ["1", first]
        for number, line in enumerate(lines, 2):
            shown += [str(number), line]
            expected += [str(number), KEY]
        self.assertEqual(cleaned([*shown, "99", last]), [*expected, "99", last])

    def test_another_window_beside_it_stays(self):
        first, *lines, last = made.private_key(self.r, 4)
        others = ["Inbox 12", "sha256:" + made.hexadecimal(self.r, 64),
                  made.hexadecimal(self.r, 64), "north-shelves-count.md", "PASSWORD=", "abc= 5"]
        shown = [line for pair in zip([first, *lines], others) for line in pair]
        expected = [line for pair in zip([first, *[KEY] * len(lines)], others) for line in pair]
        self.assertEqual(cleaned([*shown, last, "Notes"]), [*expected, last, "Notes"])
        # What stands in the line of the end, behind it, and in that of the beginning, before it.
        beside, before = f"{last} {made.run(self.r, 12)}", f"{made.run(self.r, 12)} {first}"
        self.assertEqual(cleaned([before, *lines, beside]), [before, *[KEY] * len(lines), beside])

    def test_the_last_line_can_be_a_short_one(self):
        first, *lines, last = made.private_key(self.r, 3)
        for short in ("kQ==", "aB3=", "Rk9FabcdkQ=="):
            self.assertEqual(cleaned([first, *lines, short, last]),
                             [first, *[KEY] * (len(lines) + 1), last])

    def test_without_its_end_it_goes_on_until_three_lines_in_a_row_are_none_of_it(self):
        first, *lines, _ = made.private_key(self.r, 3)
        rest = made.run(self.r, 64)
        self.assertEqual(cleaned([first, *lines, "a", "b", "c", rest]),
                         [first, *[KEY] * len(lines), "a", "b", "c", KEY])
        self.assertEqual(cleaned([first, *lines, "a", "b", "c", "d", rest]),
                         [first, *[KEY] * len(lines), "a", "b", "c", "d", rest])
        self.assertEqual(cleaned([first, "a", "b", "c", rest]), [first, "a", "b", "c", KEY])

    def test_without_its_beginning_it_goes_back_from_the_line_of_its_end(self):
        """A terminal shows the end of a long file, and what stood above has left the screen."""
        first, *lines, last = made.private_key(self.r, 3)
        rest = made.run(self.r, 64)
        self.assertEqual(cleaned([rest, "a", "b", "c", *lines, last, "$ exit"]),
                         [KEY, "a", "b", "c", *[KEY] * len(lines), last, "$ exit"])
        self.assertEqual(cleaned([rest, "a", "b", "c", "d", *lines, last, rest]),
                         [rest, "a", "b", "c", "d", *[KEY] * len(lines), last, rest])
        # Two windows side by side, and the one key ends above the line at which the other begins.
        self.assertEqual(cleaned([*lines, last, "Notes", first, *lines]),
                         [*[KEY] * len(lines), last, "Notes", first, *[KEY] * len(lines)])

    def test_with_its_end_nothing_that_stands_between_ends_it(self):
        first, *lines, last = made.private_key(self.r, 2)
        others = ["one", "two", "three", "four", "five"]
        self.assertEqual(cleaned([first, *others, *lines, last]),
                         [first, *others, *[KEY] * len(lines), last])

    def test_one_in_a_single_line_of_a_file_of_settings(self):
        first, *lines, last = made.private_key(self.r)
        whole = f'{first}\\n' + "\\n".join(lines) + f'\\n{last}\\n'
        self.assertEqual(one(f'"private_key": "{whole}",'), f'"private_key": "{KEY}",')
        found = one(f"echo '{whole}'")
        self.assertFalse([line for line in lines if line[:20] in found or line[-20:] in found])
        self.assertTrue(found.startswith(f"echo '{first}{KEY}"), found)
        self.assertTrue(found.endswith(f"{last}\\n'"), found)
        # In a window that is narrower than the line it goes on for many.
        rows = [whole[at:at + 90] for at in range(0, len(whole), 90)]
        found = cleaned(rows)
        self.assertEqual(found[1:-1], [KEY] * (len(rows) - 2))

    def test_words_about_a_private_key_stay(self):
        self.stays("# BEGIN PRIVATE KEY here", "How to make a private key for it",
                   "Begin a private key here", made.run(self.r, 64))


class Addresses(Case):
    def test_the_password_in_an_address(self):
        for scheme, host in (("postgres", "db.example.com:5432/app"), ("https", "example.com/x"),
                             ("redis", "localhost"), ("mongodb+srv", "example.com/?w=1")):
            for value in (made.password(self.r), "pw", made.run(self.r, 30), "p@ss:word"):
                with self.subTest(scheme=scheme, value=value):
                    self.assertEqual(one(f"see {scheme}://app:{value}@{host} here"),
                                     f"see {scheme}://app:{PASSWORD}@{host} here")
        self.assertEqual(one("redis" + "://:" + "secret7@localhost"),
                         f"redis://:{PASSWORD}@localhost")

    def test_an_address_without_a_password_stays(self):
        self.stays("https://example.com:8443/@user/status?a=1:2@3", "http://localhost:3000/",
                   "ssh://git@example.com:22/repo.git", "git@example.com:user/repo.git",
                   "https://user@example.com/", "postgres://app:$DB_PASSWORD@db/app",
                   "postgres://app:${DB_PASSWORD}@db/app", "https://user:<password>@example.com",
                   "https://user:****@example.com", "https://user:{password}@example.com")


class BehindTheirNames(Case):
    def test_every_name_says_what_was_there(self):
        value = made.password(self.r)
        for mark, names in ((PASSWORD, ("PASSWORD", "DB_PASSWORD", "password", "userPassword",
                                        "passwd", "Pwd", "MYSQL_PASS", "Passphrase", "passcode")),
                            (TOKEN, ("TOKEN", "access_token", "x-auth-token", "refreshToken")),
                            (KEY, ("SECRET", "client_secret", "API_KEY", "api-key", "apiKey",
                                   "aws_secret_access_key", "AccountKey", "SharedAccessKey",
                                   "SECRET_KEY", "encryption_key", "Private key", "API key"))):
            for name in names:
                for before, after in (("=", ""), (": ", ""), (' = "', '"'), ('": "', '",'),
                                      ("='", "'"), (" := `", "`"), (" => '", "',"),
                                      ('"] = "', '"'), (">", "</x>"), ("=", "&next=1"),
                                      ("=", ";User=x"), ("==\"", '"):')):
                    with self.subTest(name=name, before=before):
                        self.assertEqual(one(f"x {name}{before}{value}{after}"),
                                         f"x {name}{before}{mark}{after}")

    def test_the_header_of_a_request(self):
        value = made.run(self.r, 40, "-_")
        for scheme in ("Bearer ", "bearer ", "Basic ", "Token ", ""):
            for before, after in (("Authorization: ", ""), ('-H "Authorization: ', '" https://x.y'),
                                  ('"Authorization": "', '",'), ("Proxy-Authorization: ", "")):
                with self.subTest(scheme=scheme, before=before):
                    self.assertEqual(one(before + scheme + value + after),
                                     before + scheme + TOKEN + after)
        self.assertEqual(one("Authorization: Basic " + "dXNlcjp" + "wYXNz"),
                         f"Authorization: Basic {TOKEN}")

    def test_an_option_of_a_command(self):
        value = made.password(self.r)
        self.assertEqual(one(f"login --user user --password {value} --now"),
                         f"login --user user --password {PASSWORD} --now")
        self.assertEqual(one(f"tool -token {value}"), f"tool -token {TOKEN}")
        self.stays("--password PASSWORD", "--token string   The token")

    def test_the_names_as_a_recognizer_gives_them(self):
        value = made.password(self.r)
        self.assertEqual(one(f"DB PASSW0RD={value}"), f"DB PASSW0RD={PASSWORD}")
        self.assertEqual(one(f"APl_KEY: {value}"), f"APl_KEY: {KEY}")
        self.assertEqual(one(f"api key: {value}"), f"api key: {KEY}")
        self.assertEqual(one(f"T0KEN={value}"), f"T0KEN={TOKEN}")
        self.assertEqual(one(f"Authorlzation: Bearer {made.run(self.r, 30)}"),
                         f"Authorlzation: Bearer {TOKEN}")

    def test_one_of_less_than_eight_signs_stays(self):
        value = made.run(self.r, 8)
        self.assertEqual(one(f"PASSWORD={value}"), f"PASSWORD={PASSWORD}")
        self.stays(f"PASSWORD={value[:7]}", f'"password": "{value[:7]}"', "password: 1234567")
        self.assertEqual(one("password: " + "12345678"), f"password: {PASSWORD}")

    def test_an_ordinary_word_counts_where_it_can_be_nothing_but_the_value(self):
        word = "sunshine"
        self.assertEqual(one(f"DB_PASSWORD={word}"), f"DB_PASSWORD={PASSWORD}")
        self.assertEqual(one(f'password = "{word}"'), f'password = "{PASSWORD}"')
        self.assertEqual(one(f"JWT_SECRET={word}"), f"JWT_SECRET={KEY}")
        self.stays(f"password = {word}", "Password: required", "password=password_from_file",
                   "Token: CancellationToken", "Authorization: Bearer authentication",
                   'if token == "nocompress":', "TOKEN=the-owner-of-it", "PASSWORD = from_a_file",
                   "secret: my-tls-secret-2", "token: front-records-2", "password: dbPassword")

    def test_the_word_for_password_in_other_languages(self):
        value = made.password(self.r)
        for name in ("Passwort: ", "WLAN-Passwort: ", "DB_PASSWORT=", "Kennwort: ",
                     "Mot de passe : ", "Contrase\u00f1a: ", "Contrasena: ", "DB_SENHA=", "Senha: ",
                     "Palavra-passe: ", "Palavra passe: ", "Parola d'ordine: ",
                     "Parola d\u2019ordine: ", "Wachtwoord: ", "Databasewachtwoord: ",
                     "Has\u0142o: ", "HAS\u0141O: ", "Haslo: ", "\u015eifre: ",
                     "\u015e\u0130FRE: ", "Sifre: ", "SIFRE=", "Parola: ", "Passw0rt: ",
                     "Kennw0rt: ", "M0t de passe : ", "C0ntrasena: ", "Par0la: ", "Wachtw00rd: ",
                     "Hasl0: ", "Slfre: "):
            with self.subTest(name=name):
                self.assertEqual(one(f"{name}{value} x"), f"{name}{PASSWORD} x")
                self.assertEqual(one(f'"{name.rstrip(" :=")}": "{value}"'),
                                 f'"{name.rstrip(" :=")}": "{PASSWORD}"')

    def test_a_sentence_with_that_word_stays(self):
        self.stays("Passwort: mindestens acht Zeichen", "Kennwort vergessen?",
                   "Mot de passe : obligatoire pour entrer", "Mot de passe oubli\u00e9 ?",
                   "Contrase\u00f1a: obligatoria para entrar", "\u00bfTu contrase\u00f1a?",
                   "Senha: obrigat\u00f3ria para entrar", "Esqueceu a palavra-passe?",
                   "Parola d'ordine: obbligatoria per entrare", "Una parola: semplicemente",
                   "Wachtwoord: verplicht veld", "Wachtwoord vergeten?",
                   "Has\u0142o: wymagane przy logowaniu", "Nie pami\u0119tasz has\u0142a?",
                   "\u015eifre: zorunludur bu alan", "\u015eifremi unuttum")
        # The word can stand within another one.
        value = made.password(self.r)
        self.stays(f"Resenha: {value}", f"De\u015fifre: {value}")

    def test_a_password_that_a_program_made(self):
        """Such a one can begin like a placeholder or have a parenthesis like a part of a program.
        A few of a hundred stay for that, and no more."""
        signs = string.ascii_letters + string.digits + "!@#$%^&*()-_=+[]{};:,.<>/?"
        for line in ("DB_PASSWORD={}", "password: {}", '"password": "{}",', "api_key: {}",
                     "login --password {} -x"):
            for letters, most in ((signs, 40), (string.ascii_letters + string.digits, 25)):
                values = ["".join(self.r.choices(letters, k=14)) for _ in range(1000)]
                stay = [value for value in values if value in one(line.replace("{}", value))]
                with self.subTest(line=line, signs=len(letters)):
                    self.assertLessEqual(len(stay), most, stay)

    def test_a_placeholder_stays(self):
        self.stays("PASSWORD=$DB_PASSWORD", "PASSWORD=${DB_PASSWORD}", "PASSWORD=$(cat /run/pw1)",
                   "password: ********", "password:*********", "Password: " + "\u2022" * 8,
                   "Password: ........", "api_key=<your-api-key>",
                   "PASSWORD=%DB_PASSWORD%", 'password: "{{ db_password_2 }}"',
                   "PASSWORD=" + "x" * 12, "password: " + "0" * 8,
                   "API_KEY=your_api_key_123", "API_KEY=YOUR-API-KEY-1", "token: abcd1234...wxyz",
                   "secret: ab12\u2026\u2026cd34", "api_key: 1234****5678", "PASSWORD=[hidden-1]",
                   "Password: (at-least-8)")

    def test_what_is_no_value_stays(self):
        self.stays("OLDPWD=/home/you/src-2", "PWD=/home/you/src-2", "PWD=~/projects/2026-03",
                   "password: C:\\Users\\you\\pw-1.txt", "password=./secrets/pw-1.txt",
                   "token: 2026-03-14", "Token: 10:17:05.204", "token: 1,284.50",
                   "secret: 1.2.840.113549", "token: 2026-03-14T10:17:05Z",
                   "token: https://example.com/oauth2/token")

    def test_a_line_of_a_program_that_names_no_value_stays(self):
        self.stays('password = getpass.getpass("Password: ")', "password = read_password()",
                   "if not check_password(user.password, password):",
                   "def login(self, user, password=None, token=None, secret=UNSET):",
                   'token = os.environ["API_TOKEN"]', "token = request.headers['x-token-2']",
                   "self.password = password_hash(password)", "password = settings.DB_PASSWORD_2",
                   "const token = crypto.randomBytes(32).toString('hex')",
                   "self.assertEqual(self.ask(PATH, token=client.TOKEN_2)[0], 200)",
                   "password: str | None = None", "password: Optional[str] = None",
                   "connect(user=user, password=password, token=self._token)",
                   "$password = $_POST['password'];", "Password::make($request->password)",
                   "secret = config->client.secret_value", "password: string;",
                   "sign(privateKey: KeyObject, token: TrioToken): void", "token = os.urandom(32)",
                   'authorization = request.headers["Authorization"]',
                   'headers = {"Authorization": f"Basic {base64encode(pair).decode()}"}',
                   'f"token={self.token_2}&password={form.password!r}"',
                   "max_tokens: 100000, total_tokens: 1234567", "tokens = tokenizer.encode(text)",
                   'label: "Password", hint: "Enter at least 8 characters"',
                   '"password": "Enter at least 8 characters"', 'type="password" name="password"',
                   "Forgot your password?", "The password is kept in the file .env.2",
                   "primary key: customer_id_2", "key = 'north-shelves-2026'", "PASSWORD_FILE=/x")

    def test_a_program_that_reads_the_value_from_somewhere_has_none_without_blanks_either(self):
        self.stays("PASSWORD=os.environ['SHOP_PASSWORD']", 'PASSWORD=os.environ["SHOP_PASSWORD"]',
                   "API_KEY=os.getenv('API_KEY')", "SECRET_KEY=env('SECRET_KEY')",
                   "PASSWORD=ENV[`SHOP_PASSWORD`]", "PASSWORD=vault.read('shop/db')['password']",
                   "PASSWORD=$config->get('password')", "PASSWORD=random.choice(words)",
                   "PASSWORD=getpass.getpass()", "SECRET_KEY=get_random_secret_key()")
        # A parenthesis can stand in a password as well.
        for value in ("north(26)shelves", "north[shelves]26", "north.shelves[26]x", "(north)26'x",
                      "26north('shelves')x", "north-shelves()x", "north26("):
            with self.subTest(value=value):
                self.assertEqual(one(f"DB_PASSWORD={value}"), f"DB_PASSWORD={PASSWORD}")
        self.assertEqual(one("PASSWORD=\"north('26')x\""), f'PASSWORD="{PASSWORD}"')

    def test_what_stands_around_it_on_the_screen_stays(self):
        value = made.password(self.r)
        self.assertEqual(one(f"{{password: {value}, user: x}}"),
                         f"{{password: {PASSWORD}, user: x}}")
        self.assertEqual(one(f"The password: {value}. Keep it."),
                         f"The password: {PASSWORD}. Keep it.")
        self.assertEqual(one(f"login(password={value})"), f"login(password={PASSWORD})")
        self.assertEqual(one(f"a?token={value}&user=17"), f"a?token={TOKEN}&user=17")

    def test_a_value_that_is_cut_goes_on_in_the_next_line(self):
        value = made.run(self.r, 40, "+/")
        self.assertEqual(cleaned([f"aws_secret_access_key = {value[:22]}", value[22:]]),
                         [f"aws_secret_access_key = {KEY}", KEY])
        self.assertEqual(cleaned(["API key:", value]), ["API key:", KEY])
        self.assertEqual(cleaned(["Password:", "Notes of 2026-03-14"]),
                         ["Password:", "Notes of 2026-03-14"])

    def test_a_blank_that_was_an_underscore_is_part_of_a_value_in_quotes(self):
        value = f"{made.run(self.r, 20)} {made.run(self.r, 19)}"
        self.assertEqual(one(f'"access_token": "{value}",'), f'"access_token": "{TOKEN}",')


NETWORKS = {"4": 16, "51": 16, "55": 16, "2221": 16, "2720": 16, "34": 15, "37": 15, "36": 14,
            "38": 14, "300": 14, "305": 14, "6011": 16, "644": 16, "65": 16, "3528": 16,
            "3589": 16, "62": 16, "5018": 16, "6759": 16}


class Cards(Case):
    def written(self, number: str) -> list[str]:
        """A number as it stands on a card and on a screen."""
        sizes = {16: (4, 4, 4, 4), 15: (4, 6, 5), 14: (4, 6, 4), 19: (4, 4, 4, 4, 3)}[len(number)]
        return [number, made.grouped(number, sizes), made.grouped(number, sizes, "-")]

    def test_the_number_of_a_card_in_each_way_of_writing_it(self):
        for begins, length in {**NETWORKS, "6200": 19}.items():
            for number in self.written(made.card(self.r, begins, length)):
                with self.subTest(number=re.sub(r"\d", "9", number), begins=begins):
                    self.assertEqual(one(f"Card {number} 12/28"), f"Card {CARD} 12/28")
                    self.assertEqual(one(f"{number}, valid"), f"{CARD}, valid")

    def test_a_blank_between_its_groups_can_be_lost(self):
        number = made.grouped(made.card(self.r, "4", 16))
        for at in (4, 9, 14):
            self.assertEqual(one(number[:at] + number[at + 1:]), CARD)

    def test_another_check_digit_makes_it_an_ordinary_number(self):
        for begins, length in NETWORKS.items():
            number = made.card(self.r, begins, length)
            wrong = number[:-1] + str((int(number[-1]) + 1) % 10)
            self.stays(*(f"No. {written}" for written in self.written(wrong)))

    def test_a_number_that_no_card_has_stays(self):
        self.stays(*(made.card(self.r, begins, length) for begins, length in (
            ("1", 16), ("0", 16), ("9", 16), ("2026", 16), ("56", 16), ("4", 15), ("4", 14),
            ("4", 13), ("34", 16), ("36", 15), ("5", 12), ("4", 17), ("4", 20))))

    def test_a_number_within_a_longer_one_stays(self):
        number = made.card(self.r, "4", 16)
        fours = made.grouped(number)
        self.stays(f"9{number}", f"{number}9", f"0.{number}", f"a{number}", f"{number}b",
                   f"1234 {fours}", f"{fours} 1234", f"1234-{fours.replace(' ', '-')}")


class Accounts(Case):
    def test_the_account_number_of_every_country(self):
        for country, length in scrub._LENGTHS.items():
            number = made.account(self.r, country, length)
            with self.subTest(country=country):
                self.assertEqual(one(f"IBAN {number} BIC EXAMPLE0"),
                                 f"IBAN {ACCOUNT} BIC EXAMPLE0")
                self.assertEqual(one(f"Pay to {made.grouped(number)}."), f"Pay to {ACCOUNT}.")

    def test_the_letters_of_a_bank_as_a_recognizer_gives_them(self):
        for bank in ("OOIO", "LOYD", "SBOI", "AIBK"):
            number = made.account(self.r, "GB", 22, bank)
            for misread in ("O0", "I1", "Il", "S5", "B8"):
                with self.subTest(bank=bank, misread=misread):
                    found = number[:4] + number[4:].replace(*misread)
                    self.assertEqual(one(f"to {made.grouped(found)} end"), f"to {ACCOUNT} end")

    def test_the_digits_as_a_recognizer_gives_them(self):
        number = made.account(self.r, "DE", 22, "100000")
        for misread in ("0O", "1l", "1I"):
            with self.subTest(misread=misread):
                self.assertEqual(one("DE" + number[2:].replace(*misread)), ACCOUNT)

    def test_another_check_or_length_or_country_makes_it_an_ordinary_number(self):
        number = made.account(self.r, "DE", 22)
        wrong = number[:-1] + str((int(number[-1]) + 1) % 10)
        self.stays(wrong, made.grouped(wrong), number + "0", number[:-1], "X" + number,
                   made.account(self.r, "ZZ", 22), made.account(self.r, "DE", 20),
                   made.account(self.r, "US", 22))


class AsTesseractReadsThem(Case):
    """The engine `tesseract` misreads such a text in ways of its own."""

    def test_the_lines_around_a_private_key_lose_their_dashes(self):
        first, *lines, last = made.private_key(self.r)
        for begins, ends in ((first.strip("-"), last.strip("-")), (first[5:], last[5:])):
            with self.subTest(begins=begins, ends=ends):
                self.assertEqual(cleaned([begins, *lines, ends]),
                                 [begins, *[KEY] * len(lines), ends])
        # Such words count at the beginning of their line alone.
        self.stays(f"the line {first.strip('-')} begins", *lines[:2])

    def test_a_line_of_a_private_key_comes_in_pieces(self):
        first, line, *_, last = made.private_key(self.r)
        for read in (f"{line[:20]} {line[20:27]} {line[27:]}", f"{line[:20]}@{line[20:]}",
                     f"{line[:3]} {line[3:40]} {line[40:]}", f"{line[:60]} {line[60:]}=="):
            with self.subTest(read=read):
                self.assertEqual(cleaned([first, read, last]), [first, KEY, last])
        # A line with a word is one of another window, and keeps the word.
        self.assertEqual(cleaned([first, f"commit {line[:40]}", last]),
                         [first, f"commit {KEY}", last])
        self.stays(first, "a b c 12 D", "Notes 14 of 20", last)

    def test_a_key_goes_on_behind_a_piece_that_tells_nothing(self):
        key = made.keys(self.r)["sk-proj-"]
        for pieces in ([key[:50], "aB", key[50:]], [key[:50], "aBc", "x", key[50:]],
                       [key[:40], "Ab", key[40:80], "Ab", "c", key[80:]]):
            with self.subTest(pieces=len(pieces)):
                self.assertEqual(one(f"new: {' '.join(pieces)} end"), f"new: {KEY} end")
        # Not behind three, nor behind the name of something else.
        rest = made.run(self.r, 20)
        for between in ("a b c", "and", "old:"):
            self.assertEqual(one(f"{key} {between} {rest}"), f"{KEY} {between} {rest}")

    def test_a_zero_is_an_at_sign(self):
        for begins in ("ghp_", "sk-ant-", "pypi-", "npm_"):
            key = made.keys(self.r)[begins]
            with self.subTest(begins=begins):
                self.assertEqual(one(f"new: {key[:20]}@{key[21:]} end"), f"new: {KEY} end")
        key = made.keys(self.r)["ghp_"]
        self.assertEqual(one(f"https://{key}@example.com/a/b"), f"https://{KEY}@example.com/a/b")

    def test_a_capital_i_is_a_t(self):
        key = made.keys(self.r)["ASIA"]
        self.assertEqual(one(f"id {key[:2]}T{key[3:]} end"), f"id {KEY} end")

    def test_a_name_closes_with_a_curly_quotation_mark(self):
        value = made.password(self.r)
        self.assertEqual(one(f"\u201cpassword\u201d: \u201c{value}\u201d,"),
                         f"\u201cpassword\u201d: \u201c{PASSWORD}\u201d,")
        self.assertEqual(one(f"\u2018password\u2019: '{value}'"),
                         f"\u2018password\u2019: '{PASSWORD}'")

    def test_a_blank_comes_into_a_value(self):
        value = made.password(self.r)       # with a `!` in its middle
        for read in (value.replace("!", "! "), value.lower().replace("!", "! ")):
            self.assertEqual(one(f'password = "{read}"'), f'password = "{PASSWORD}"')
        self.stays('password = "see chapter 12"', 'token = "%Begins: $length"',
                   'authorization = \'WSSE profile="UsernameToken"\'', 'secret = "in the vault"',
                   'password = "$ {DB_PASSWORD_2}"', 'password = "ask lantern"')

    def test_a_blank_comes_into_an_address(self):
        value = made.password(self.r)
        for read, left in (("https: //app:{}@example.com/x", "https: //app:{}@example.com/x"),
                           ("https://app: {}@example.com/x", "https://app: {}@example.com/x"),
                           ("redis://:{} @example.com", "redis://:{} @example.com")):
            with self.subTest(read=read):
                self.assertEqual(one(read.format(value)), left.format(PASSWORD))
                self.assertEqual(one(read.format(value.replace("!", "! "))), left.format(PASSWORD))
        self.stays("https://example.com: write to@example.com", "https://example.com:8080 a@b.c",
                   "http://localhost:8080 mail@example.com", "http://localhost: a b c@example.com",
                   '"https://app:", "@example.com"')

    def test_what_hides_or_replaces_a_value_is_misread_too(self):
        self.stays("Password: **#**#x*", "PASSWORD=S{DB_PASSWORD}", "PASSWORD=${DB_PASSWORD}")


class WhatStays(Case):
    """What a person looks for. It looks like chance too, and has no form of a secret."""

    def test_the_identifier_of_a_commit(self):
        for _ in range(500):
            whole = made.hexadecimal(self.r, 40)
            self.stays(f"commit {whole}", whole, f"{whole[:7]} Repair the count of the shelves")

    def test_an_identifier_made_by_chance(self):
        for _ in range(500):
            made_one = str(uuid.UUID(int=self.r.getrandbits(128), version=4))
            self.stays(made_one, f"job id: {made_one}", made_one.upper(), f"id={made_one}")

    def test_the_hash_of_a_file(self):
        for length in (32, 40, 64, 128):
            for _ in range(200):
                found = made.hexadecimal(self.r, length)
                self.stays(f"{found}  intake_ledger_07.csv", f"sha256:{found}", found.upper())

    def test_the_number_of_an_order_or_a_parcel(self):
        self.stays("Order no. 4500123456, delivery 80012345", "Invoice 2026-000417", "PO-4500123",
                   "QF-20817  A3  51.50  not checked", "Ticket #1234567", "1Z999AA10123456784",
                   "00340434161094042557", "Customer 100045 / 7 of 12")

    def test_a_telephone_number(self):
        self.stays("+1 555 010 9999", "(555) 010-1234", "Tel. 030 901820 12", "+44 20 7946 0958",
                   "0049 30 5550100", "555-0100 ext. 12")

    def test_a_time_a_price_and_a_version(self):
        self.stays("2026-03-14T10:17:05.204Z", "2026-03-14 10:17 to 11:05", "14.03.2026 10:17",
                   "1773483425204", "1773483425204123", "Total 1,284.50 EUR, 23% of 5,310.00",
                   "$4,111.11 of $41,111.11", "Python 3.13.5, build 159.0.8154.58",
                   "v2.14.0-rc.1+build.20260314", "192.0.2.14:8443 fe80::1ff:fe23:4567:890a")

    def test_a_long_file_name(self):
        self.stays("north-shelves-count-2026-03-14-second-draft-v3-final.xlsx",
                   "IMG_20260314_101705.jpg", "libexample.so.1.2.3", "/usr/lib/python3/dist",
                   "C:\\Users\\you\\Documents\\Report of 2026 (final 2).docx",
                   "https://example.com/reset?user=17&next=/home&tab=keys#section-4")

    def test_rows_of_numbers(self):
        rows = random.Random(7)
        for _ in range(300):
            row = " ".join(str(rows.randrange(1000, 10000)) for _ in range(6))
            self.stays(row)


class Known(Case):
    """The values that a caller knows, as the variables of a job."""

    def test_a_known_value_goes_wherever_it_stands(self):
        value = "correct horse"
        self.assertEqual(cleaned([f"a {value} b", f"x{value}y {value}", "correct"], [value]),
                         [f"a {VARIABLE} b", f"x{VARIABLE}y {VARIABLE}", "correct"])

    def test_two_of_them_side_by_side(self):
        self.assertEqual(one("a northshelves2026 b", ["northshe", "lves2026"]), f"a {VARIABLE} b")
        self.assertEqual(one("ab.ab.ab", ["ab"]), f"{VARIABLE}.{VARIABLE}.{VARIABLE}")

    def test_it_is_found_exactly_as_it_is(self):
        value = "a.b*c+d(e"
        self.assertEqual(one(f"[{value}] a-b*c+d(e A.B*C+D(E", [value]),
                         f"[{VARIABLE}] a-b*c+d(e A.B*C+D(E")

    def test_the_longer_of_two_leaves_nothing_of_the_shorter(self):
        self.assertEqual(one("x northshelves y", ["northshe", "northshelves"]), f"x {VARIABLE} y")
        self.assertEqual(one("x northshelves y", ["northshe", "eshelves", "shelves!"]),
                         f"x {VARIABLE}lves y")

    def test_a_word_of_a_mark_can_be_a_value(self):
        self.assertEqual(one(f"password left out {KEY}", ["password", "left out", "key left"]),
                         f"{VARIABLE} {VARIABLE} {KEY}")

    def test_an_empty_value_is_none(self):
        self.assertEqual(one("a b", [""]), "a b")


class TheMarks(Case):
    def test_every_kind_has_its_mark_and_no_mark_is_a_word(self):
        for mark in (KEY, TOKEN, PASSWORD, CARD, ACCOUNT, VARIABLE):
            with self.subTest(mark=mark):
                self.assertEqual(scrub.unmarked(f"a {mark} b").split(), ["a", "b"])
                self.assertEqual(scrub.unmarked(f"x:{mark}@y").split(), ["x:", "@y"])
        self.assertEqual(scrub.unmarked("[a key left out] key left out"),
                         "[a key left out] key left out")

    def test_a_line_that_has_marks_stays(self):
        self.stays(f'password = "x{KEY}"', f'password = "{made.run(self.r, 9)} {KEY}"',
                   f"password: {PASSWORD}", f"x{KEY}y{TOKEN}z",
                   f"https://app:{PASSWORD}@example.com/x", f"4111 {CARD} 1111", f"DE{ACCOUNT}")

    def test_as_many_lines_come_out_as_go_in(self):
        self.assertEqual(cleaned([]), [])
        self.assertEqual(cleaned(("", " ", "a")), ["", " ", "a"])


class ASecondTime(Case):
    """What went through it once goes through it again unchanged."""

    def pieces(self) -> list[str]:
        keys = list(made.keys(self.r).values())
        return [*keys, made.signed_token(self.r), *made.private_key(self.r, 2),
                made.card(self.r, "4", 16), made.grouped(made.card(self.r, "51", 16)),
                made.account(self.r, "DE", 22), made.password(self.r), made.run(self.r, 30),
                "PASSWORD=", "token: ", "api_key", "Authorization: Bearer ", "https://app:", "@",
                "://", '"', "'", "=", ":", "$", "<", "&", "(", ",", " ", "  ", "-", "_", ".", "a",
                "word", "2026-03-14", "4111", "DE", KEY, PASSWORD, CARD, "[", "left out]", "[key",
                "northshelves", "password", *(key[:9] for key in keys[::4])]

    def test_whatever_stands_beside_each_other(self):
        known = ["northshelves", "password", "left out", "word2026"]
        for turn in range(1500):
            if not turn % 100:
                pieces = self.pieces()
            lines = ["".join(self.r.choices(pieces, k=self.r.randrange(1, 7)))
                     for _ in range(self.r.randrange(1, 5))]
            for values in ((), known):
                found = cleaned(lines, values)
                self.assertEqual(len(found), len(lines))
                self.assertEqual(cleaned(found, values), found, lines)


class TheTime(Case):
    """No line takes long, whatever stands in it."""

    LONG = 100_000

    def quick(self, lines: list[str]) -> None:
        begun, found = time.process_time(), scrub._found

        def in_time(*given):
            self.assertLess(time.process_time() - begun, 3.0)
            return found(*given)

        with mock.patch.object(scrub, "_found", side_effect=in_time):
            cleaned(lines, ["aaaaaaaa", "password"])
        self.assertLess(time.process_time() - begun, 3.0)

    def test_a_line_that_nearly_has_a_form(self):
        frame = "-" * 5
        begins = [begins for key in scrub._KEYS for begins in key.begins.split("|")]
        fours = made.grouped(made.card(self.r, "4", 16)) + " "
        pieces = [
            *"aA0-= 4.:\"/\\I_", *begins, *(f"{begin}aB3" for begin in begins),
            f"{frame}BEGIN ", f"{frame}BEGIN PRIVATE ", "-BEGIN PRIVATE KEY-", "-END PRIVATE KEY",
            "://", "://a:", "://a:b", "://a:" + "b@", "eyJabcdefgh.", "eyJabcdefgh.a", "eyJ.",
            "password", "password=", "password=$", "password: ", 'password="', "password='$",
            "password=\u201c", "-password", "--password ", "-token -", "password=a&b=",
            "password=a;b c=", "password=a.", "password=a->", "Authorization: Bearer ", "api_",
            "secret_key", "pass", "password: a b ", fours, fours[:5], fours[:4] + "-", "4 ",
            "3400 ", "5500" * 4 + " ", "DE12 ", "DE12", "DE", "D E", "12 ", "aB3", "aB3 ",
            "aB3aB3aB3 ",
            "aB3aB3aB3.", "aB3aB3aB3\u00d7", "a ", "a.b.", "MII+/", "\\n", KEY, KEY[:-1],
            "[key ", "left out]"]
        for piece in pieces:
            with self.subTest(piece=piece):
                self.quick([(piece * (self.LONG // len(piece) + 1))[:self.LONG]])

    def test_one_that_is_full_of_them(self):
        """What is found must not have to be taken out before the next one can be."""
        some = [*made.keys(self.r).values(), made.signed_token(self.r),
                made.card(self.r, "4", 16), made.grouped(made.card(self.r, "4", 16)),
                made.account(self.r, "DE", 22), made.grouped(made.account(self.r, "DE", 22)),
                f"password={made.password(self.r)}", f"api_key: {made.run(self.r, 32)}",
                f"https://app:{made.password(self.r)}@example.com", "aaaaaaaa", "password"]
        for one_of_them in some:
            for between in (" ", ", ", "&", "-", ""):
                piece = one_of_them + between
                with self.subTest(begins=one_of_them[:8], between=between):
                    self.quick([piece * (self.LONG // len(piece))])

    def test_one_that_has_a_beginning_and_then_nothing_that_fits(self):
        for front in ("password=", 'token: "', made.keys(self.r)["sk-proj-"], "://a:", "4111 ",
                      "-BEGIN PRIVATE KEY-", "Authorization: Bearer ", "DE12 ", "eyJabcdefgh.a"):
            for sign in ("a", "A", "1", " ", ".", "=", "a ", "aB3", "aB3 ", "$", "&a"):
                with self.subTest(front=front[:20], sign=sign):
                    self.quick([front + (sign * self.LONG)[:self.LONG]])

    def test_many_lines_of_which_each_could_go_on(self):
        key = made.keys(self.r)["sk-proj-"]
        first, line, *_, last = made.private_key(self.r)
        for lines in ([key], [key[:9]], ["a"], [key, "a"], ["password:"], [first], [last],
                      [first, "a"], [last, first], [first, line], [line, last]):
            with self.subTest(first=lines[0][:12], lines=len(lines)):
                self.quick(lines * (5000 // len(lines)))


if __name__ == "__main__":
    unittest.main()
