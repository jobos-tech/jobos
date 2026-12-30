"""A password as a person writes it (`jobos.server.scrub`): below its name in a form, behind a short
name in a chat, in a sentence, in a command, and as several words. What looks alike and is none has
to stay. The passwords are made at run time (`tests.secret_examples`)."""

import itertools
import re
import unittest
import uuid
from unittest import mock

from jobos.server import scrub
from jobos.server.scrub import cleaned
from tests import secret_examples as made
from tests import test_scrub
from tests.test_scrub import ACCOUNT, KEY, PASSWORD, TOKEN, one


class Case(test_scrub.Case):
    def setUp(self):
        super().setUp()
        self.passwords = made.passwords(self.r)
        self.value = made.password(self.r)

    def goes(self, *ways: str) -> None:
        """Every kind of password goes from every way of writing it, and nothing else does."""
        for way in ways:
            for kind, value in self.passwords.items():
                with self.subTest(way=way, kind=kind):
                    self.assertEqual(one(way.format(value)), way.format(PASSWORD))


class BelowItsName(Case):
    NAMES = ("Password", "Password:", "password", "PASSWORD", "Password *", "Password*:",
             "\u2022 Password", "Root password", "Your new password", "Database password:",
             "WLAN password (5 GHz)", "Passphrase", "Passwort", "Mot de passe :",
             "Contrase\u00f1a", "PW", "pw:", "Pass:", "Here is the password",
             "The password for the test server:", "The password for db.example.com:",
             "Can you test it? The password:", "Can you test it? The password :",
             "what is the password?",
             "And the password for the shop?", "Le mot de passe pour le shop :",
             "The password for the test server is", "Das Passwort f\u00fcr den Shop lautet",
             "Could you please send me the new admin password",
             "The password for the shop\uff1a")

    def test_the_password_stands_alone_in_the_next_line(self):
        for name in self.NAMES:
            for kind, value in self.passwords.items():
                with self.subTest(name=name, kind=kind):
                    self.assertEqual(cleaned(["Notes", name, value, "Notes"]),
                                     ["Notes", name, PASSWORD, "Notes"])
        for before, after in (("  ", " "), ('"', '"'), ("`", "`"), ("\u201c", "\u201d"),
                              ("| ", "")):
            with self.subTest(before=before):
                self.assertEqual(cleaned(["Password", f"{before}{self.value}{after}"]),
                                 ["Password", f"{before}{PASSWORD}{after}"])

    def test_lines_of_another_column_and_the_author_of_a_message_can_come_between(self):
        between = ["Ada Example 10:17", "OPS-311 is done", "north-shelves-count-2026.xlsx", "Mail",
                   "Files", "Calls"]
        for count in range(scrub.BELOW + 1):
            lines = ["The password for the test server:", *between[:count], self.value]
            with self.subTest(count=count):
                self.assertEqual(cleaned(lines), [*lines[:-1], PASSWORD])
        self.stays_together("The password for the test server:", *between, self.value)

    def stays_together(self, *lines: str) -> None:
        self.assertEqual(cleaned(lines), list(lines))

    def test_each_name_has_one_password(self):
        """In a page of two columns two names can come first and then the two passwords."""
        first, second, third, *_ = self.passwords.values()
        self.assertEqual(cleaned(["Password", "Password:", first, second, third]),
                         ["Password", "Password:", PASSWORD, PASSWORD, third])
        for hidden in ("\u2022" * 8, "* * * * * *", "........", PASSWORD, f'"{PASSWORD}"',
                       f"| {PASSWORD}", f"\u201c{PASSWORD}\u201d"):
            with self.subTest(hidden=hidden):
                self.stays_together("Password", hidden, first)
                self.assertEqual(cleaned(["Password", "Password", hidden, first]),
                                 ["Password", "Password", hidden, PASSWORD])
        self.assertEqual(cleaned(["Password", "...", first]), ["Password", "...", PASSWORD])
        # A mark within a line that has more says nothing of the password that is waited for.
        self.assertEqual(cleaned(["Password", f"api_key: {KEY}", "Typing ...", first]),
                         ["Password", f"api_key: {KEY}", "Typing ...", PASSWORD])

    def test_a_program_in_a_terminal_does_not_show_what_is_typed(self):
        for asked in ("[sudo] password for user:", "user@db's password:", "db\u2019s password:",
                      "Password for 'https://user@example.com':",
                      "Enter passphrase for key '/home/you/.ssh/shop':"):
            with self.subTest(asked=asked):
                self.stays_together(asked, self.value)

    def test_a_line_that_does_not_end_with_the_name_asks_for_none(self):
        for line in ("The password was changed", "Password reset", "Passwords and keys",
                     "I send you the password by phone", "pass", "All tests pass",
                     "one two three four five six seven eight nine ten password",
                     "I need the root password please"):
            with self.subTest(line=line):
                self.stays_together(line, self.value)

    def test_what_stands_below_a_name_and_is_no_password(self):
        for line in ("Sign in", "Remember me", "Show", "user1@example.com", "db01.example.com",
                     "db01.example.com:8443", "db01.local:8443", "db-01.example.internal",
                     "db-01.example.internal:8443", "user@db:~$", '"shelves-2":"north-2"',
                     "https://example.com/reset-2", ".shelves-2026{", "count_shelves2(",
                     "self.shelves_2[", "name='shelves-2'",
                     "root@db2:/srv/shop-2#", "/srv/backup-2026", "north-shelves-count-2026.xlsx",
                     "intake_ledger_07.csv", "notes-2026.md", "2026-03-14", "10:17:05.204",
                     "Python3.13.5", "v2.14.0-rc.1", "OPS-31112", "PO-4500123", "#1234567",
                     "4500123456", "Example10:17", "1920x1080", "1,284.50EUR", "--no-cache2",
                     "1Password", "JavaScript,", "@pytest.mark.skipif2",
                     "retries=self.retries_2,", "<shop-2/>", "$DB_PASSWORD_2", "Maple42",
                     "\u201eshop-2026\u201c", "userPassword2()", "{shop_2026}", "OneNote",
                     "#_-_-_-_-_-_-_-_", "+--------+", "_currentIndex"):
            for name in ("Password", "Password:", "The password for the shop:"):
                with self.subTest(line=line, name=name):
                    self.stays_together(name, line)

    def test_the_hash_of_a_file_and_an_identifier_stay_there_as_well(self):
        for length in (32, 40, 64, 128):
            found = made.hexadecimal(self.r, length)
            for line in (found, found.upper(), f"sha256:{found}", found.replace("f", "F")):
                with self.subTest(length=length, line=line[:12]):
                    self.stays_together("Password", line)
        self.stays_together("Password:", str(uuid.UUID(int=self.r.getrandbits(128))))
        # A program makes passwords of the same signs, and such a one has another length.
        self.assertEqual(cleaned(["Password:", made.hexadecimal(self.r, 24)]),
                         ["Password:", PASSWORD])
        self.assertEqual(one(f"the password is {made.hexadecimal(self.r, 32)}"),
                         f"the password is {PASSWORD}")

    def test_a_link_for_whoever_forgot_his_password_asks_for_none(self):
        for link in ("Forgot your password?", "Forgot password?", "Reset password",
                     "> Lost your password?", "Change password", "Set a password"):
            with self.subTest(link=link):
                self.stays_together(link, self.value)
        self.assertEqual(cleaned(["I forgot the password", self.value]),
                         ["I forgot the password", PASSWORD])

    def test_one_that_is_as_mixed_as_a_key_can_look_like_something_else(self):
        one, two, three = (made.run(self.r, 4) for _ in range(3))
        for value in (f"{one}{two}.{three}", f"{one}@{two}.{three}"):
            with self.subTest(value=value):
                self.assertEqual(cleaned(["Password", value]), ["Password", PASSWORD])


class AsInAChat(Case):
    def test_a_short_name(self):
        self.goes("PW: {}", "pw: {}", "pw = {}", "pw:{}", "Pw: {} for the shop", "Pass: {}",
                  "pass: {}", "pass:{}", "pass = {}", "PWs: {}", 'pw: "{}"', "pw: `{}`, thanks",
                  "pw: \u201c{}\u201d", "**pw:** {}", "**pass:** {}", "user_pw: {}",
                  "Hi, the pw: {}.", "pw\uff1a{}",
                  "openssl rsa -in shop.pem -passin pass:{}")

    def test_the_name_and_a_blank(self):
        self.goes("password {}", "user admin, password {}", "use password {} for now", "pw {}",
                  "Passwort {}", "Mot de passe {}", "nmcli dev wifi connect SHOP password {}")
        self.goes('password "{}"', "the password '{}' for the shop", "password `{}`",
                  "password \u201c{}\u201d")
        for begins in "!#$%&*+?@~":
            with self.subTest(begins=begins):
                self.assertEqual(one(f"password {begins}{self.value}"), f"password {PASSWORD}")

    def test_the_name_and_a_blank_is_not_enough_for_everything(self):
        """A file, a computer, a field of a program and a verb stand there as well."""
        self.stays("password userName", "Password TextField", "password v2.14.0-rc.1",
                   "password notes-2026.md", "password user1@example.com", "password OPS-31112",
                   "password (at-least-8)", "password --stdin2", "password <shop-2026>",
                   "password [folder/]shelves-2", "password cross-site", 'password "north-shelves"',
                   "password 'must have 8 or more'", f"pass {self.value}",
                   "please pass h11.CLIENT_2", f"passes {self.value}", f"pwx {self.value}",
                   f"compass: {self.value}", f"npw: {self.value}", f"pass :{self.value}")

    def test_a_dash(self):
        self.goes("password - {}", "password \u2013 {}", "pw \u2014 {}", "pass - {}",
                  "password -> {}", "password \u2192 {}")

    def test_the_title_of_a_page(self):
        self.stays("Reset your password - Office365", "Change password - WordPress",
                   "Forgot password - LinkedIn", "Lost your password? - Shop2026",
                   "Set a new password - DocuSign - Notes", "Password - 1Password",
                   "Password - db-01.example.com", "Password - user1@example.com",
                   "Password \u2013 v2.14.0-rc.1", "Setup password - v2.14.0-rc.1")
        self.assertEqual(one(f"Setup password - {self.value}"), f"Setup password - {PASSWORD}")

    def test_the_name_of_the_user_and_a_stroke(self):
        self.goes("login admin / {}", "Login: admin / {}", "log in as admin / {}",
                  "The credentials for the shop: admin@shop / {}", "creds admin / {} (old)",
                  "Log-in: admin / {}")
        for way in ("user name: admin / {}", "account SHOP\\admin / {}", "username: admin / {}",
                    "user / password: admin / {}", "access: admin / {}", "pw admin / {}",
                    "user admin / {}"):
            for value in (self.value, self.passwords["a number between two words"],
                          self.passwords["made by a program"], f"{made.run(self.r, 9)}-x"):
                with self.subTest(way=way, value=value):
                    self.assertEqual(one(way.format(value)), way.format(PASSWORD))
        # So does the path of a page begin.
        self.stays("user stories / sprint-2026-13", "access rights / group-policy-2",
                   "account settings / WordPress", "password rules / shop_2026")
        self.stays("login page / sign-up-form", "user guide / v2.14.0-rc.1",
                   f"admin / {self.value}", "login admin / notes-2026.md",
                   f"login now. admin / {self.value}", "account 1000 / 2026-000417",
                   f"login a b c d e / {self.value}")

    def test_the_result_of_a_test(self):
        self.stays("Pass: 14, Fail: 2", "PASS: test_login_2 (0.01s)", "Pass: test_login_2",
                   "--- PASS: TestLogin2 (0.00s)", "pass: tests/check-2.sh", "pass: login2_test",
                   "PASS: gcc.dg/count-2.c (test for excess errors)", "PASS: north-shelves-7",
                   "test_login_2 pass 0.12s", "PASS login-form-2", "Pass 2026-03-14",
                   "| login-form-2 | PASS |", "PASSED: tests/check-2.sh", "Pass: all-of-it",
                   "Pass: shop.tests.login_2", "Pass: shop/test-login/2", "PASS: LoginForm")
        self.assertEqual(one("PASS: maple2026harbor"), f"PASS: {PASSWORD}")
        for value in ("Test1234!", "test12345", self.passwords["words and a number with hyphens"]):
            with self.subTest(value=value):
                self.assertEqual(one(f"Pass: {value}"), f"Pass: {PASSWORD}")

    def test_a_chat_of_three_messages(self):
        lines = ["Ada Example 10:17", "Can you look at the test server?", "Ben Sample 10:18",
                 "Sure. The password for the test server?", "Ada Example 10:18", self.value,
                 "Ben Sample 10:19", "Thanks, OPS-31112 is done"]
        self.assertEqual(cleaned(lines), [*lines[:5], PASSWORD, *lines[6:]])


class InASentence(Case):
    def test_it_says_what_the_password_is(self):
        self.goes("the password is {}", "The password is: {}", "The new password is {}, thanks.",
                  "password is still {}", "The password is now: {}", "The password is '{}'.",
                  "I set the password to {}", "please change your admin password to {}",
                  'I set the password to "{}"', "Set the password to {}",
                  "The password was changed to {}", "the password has been reset to {}",
                  "reset the password to {}", 'The "password" is {}', "**Password** - {}",
                  "password set to {}", "pw is {}", "My pass is {} now")

    def test_it_says_what_the_password_is_for(self):
        self.goes("The password for the test server is {}", "password for db.example.com is {}",
                  "The password of the shop: {}", "password to the shop = {}",
                  "The password (test server) is {}", "pw for the shop: {}")

        for word in ("for", "of", "to", "on", "at", "in", "from", "f\u00fcr", "von", "zu", "zum",
                     "zur", "pour", "de", "du", "para", "per", "di", "voor", "van", "do", "dla"):
            with self.subTest(word=word):
                self.assertEqual(one(f"pw {word} shop: {self.value}"),
                                 f"pw {word} shop: {PASSWORD}")

    def test_in_the_other_languages(self):
        self.goes("Das Passwort ist {}", "Das Kennwort f\u00fcr den Shop lautet {}",
                  "Le mot de passe est {}", "La contrase\u00f1a es {}", "A senha \u00e9 {}",
                  "La parola d'ordine \u00e8 {}", "Het wachtwoord is {}")

    def test_a_word_of_a_program_can_be_within_a_word_of_a_password(self):
        for value in ("monkeyBanana", "strawberryHorse", "compassNorth", "SpringfieldLake"):
            with self.subTest(value=value):
                self.assertEqual(one(f"the password is {value}"), f"the password is {PASSWORD}")

    def test_a_sentence_about_a_password_stays(self):
        self.stays("I forgot my password again", "password reset", "The password is wrong",
                   "The password is required!", "the password is important!!",
                   "Password required!!!", "The password is case-sensitive",
                   "The password is in the file .env.2", "The password is not set",
                   "The password for user2026 is wrong", "Has the password been changed?",
                   "password: str | None = None", "The password is <shop-2026>",
                   "The password is $DB_PASSWORD_2", "password for Office365",
                   f"The password works. {self.value}", "The password is short",
                   "The password for the shop works. The next file is shelves-2026.",
                   "The password is 2026-03-14", f"password for the shop {self.value}",
                   f"The password to {self.value}")

    def test_what_a_program_calls_so_is_no_password(self):
        self.stays("password is userName", "pw: authToken", "password is TextField",
                   "password is newPassword", "password is hashedValue", "pw = getPrompt",
                   'pw = f"{user}:{shop_2}"', "pw=user&amp;2026", "pw = {shop_2",
                   "password is $shopLantern", "password is shop.mapleCopper",
                   "password is user=northshelves", "password is \u00abshop-2026\u00bb",
                   "password is \u201eshop-2026\u201c", "password is shop\u20132026",
                   "password is shop\\user-2",
                   "pass = $self->{shop2}", "pw = shop2026()", 'pw name="shop-2"')


class WordsAlone(Case):
    WORDS = "correct horse battery staple"

    def test_behind_the_name_and_a_colon_at_the_end_of_the_line(self):
        for words in (self.WORDS, self.WORDS.title(), self.WORDS.replace(" ", "-"), "sunshine",
                      "blue horse lamp", "blue horse", "Sunshine", "SUNSHINE", "changeme"):
            for way in ("Password: {}", "password: {}", "The new password: {}", "  password: {}",
                        "- Password: {}", "WLAN password (5 GHz): {}", "user admin, pw: {}",
                        "Password for the shop: {}", "Passphrase: {}", "pwd: {}", "Passcode: {}"):
                with self.subTest(way=way, words=words):
                    self.assertEqual(one(way.format(words)), way.format(PASSWORD))

    def test_below_a_name_with_a_colon(self):
        for words in (self.WORDS, "blue horse lamp", "blue horse", "blue-horse", "sunshine"):
            with self.subTest(words=words):
                self.assertEqual(cleaned(["Password:", f" {words}"]),
                                 ["Password:", f" {PASSWORD}"])
                for name in ("Password", "Passwort:"):
                    self.assertEqual(cleaned([name, words]), [name, words])
        # Only four words and more are told from the text of the next column.
        self.assertEqual(cleaned(["Password:", "Notes", self.WORDS]),
                         ["Password:", "Notes", PASSWORD])
        for lines in (["Password:", "Notes", "sunshine"], ["Password:", "Notes", "blue horse lamp"],
                      ["Password:", *["Notes"] * (scrub.BELOW + 1), self.WORDS]):
            self.assertEqual(cleaned(lines), lines)

    def test_what_is_said_of_a_password(self):
        self.stays("Password: required", "Password: must not be empty", "password: not set yet",
                   "Password: at least eight characters", "Password: Incorrect",
                   "password: optional", "password: password updated successfully",
                   "Password: unchanged", "Password: Hidden", "Password: PROTECTED",
                   "Password: sun", "Password: horse up lamp",
                   "Password: " + " ".join(["horse"] * 9),
                   "In what follows, on every page and more, the password: sunshine")
        for button in ("Continue", "continue", "Sign in", "sign up", "Forgot password", "username",
                       "Register", "register", "remember"):
            with self.subTest(button=button):
                self.assertEqual(cleaned(["Password:", button]), ["Password:", button])

    def test_where_a_line_of_a_form_is_not_likelier_than_a_sentence(self):
        self.stays("password sunshine", "the password is sunshine", "password = sunshine",
                   "password - sunshine", "pass: sunshine", "Password: sunshine and more to say",
                   "password: sunshine, horse", "passwd: sunshine", "Passwort: sonnenschein",
                   "shop.password: sunshine", "user: admin password: sunshine",
                   "mysql -psunshine", "change_password: sunshine", "password: userName")


class InACommand(Case):
    WAYS = ("mysql -uroot -p{}", "mysqldump -h db -uadmin -p{} shop > shop.sql",
            "mysqladmin -u root -p{} status", "mysqlimport -p{} shop", "mysqlshow -p{}",
            "mysqlcheck -p{} shop", "mariadb -p{}", "mariadb-dump -p{} shop",
            "mariadb-admin -p{}", "mariadb-import -p{} shop", "7z x -p{} shop.7z",
            "7za a -p{} shop.7z", "7zr x -p{} s.7z", "7zz x -p{} s.7z", "rar a -hp{} shop.rar",
            "unrar x -p{} shop.rar", "sshpass -p {} ssh user@db",
            "sshpass -p{} ssh -p 2222 user@db", "mongosh -u a -p {}", "mongodump -u a -p {}",
            "mongorestore -p {}", "mongoimport -p {}", "mongoexport -p {}", "mongo -u a -p {}",
            "cqlsh -u a -p {}", "docker login -u a -p {} registry.example.com",
            "podman login -p {}", "oc login -u a -p {}", "az login -u a -p {}",
            "helm registry login -u a -p {}", "curl -u name:{} https://example.com",
            "curl -sSu name:{} https://example.com", "curl -uname:{} https://example.com",
            "curl -U name:{} https://example.com", "curl --user name:{} -X POST https://x.y",
            "curl --proxy-user name:{} https://example.com", "curl --user=name:{} https://x.y",
            "http -a name:{} example.com", "https --auth name:{} example.com",
            "redis-cli -h cache -a {} ping", "valkey-cli -a {} ping",
            "smbclient -U name%{} //db/s", "smbget -U name%{} smb://db/s",
            "rpcclient -U name%{} db",
            "net -U SHOP\\name%{} user", "smbclient --user=name%{} //db/s",
            "ldapsearch -x -D cn=a,dc=b -w {}", "ldapadd -w {}", "ldapmodify -w {}",
            "ldapdelete -w {}", "ldapwhoami -w {}", "ldappasswd -w {}",
            "sqlcmd -S db -U sa -P {}", "bcp shop out -U sa -P {}", "zip -P {} shop.zip a",
            "unzip -P {} shop.zip", "ipmitool -H db -U a -P {} power status",
            "mosquitto_pub -u a -P {} -t shop", "mosquitto_sub -P {} -t shop",
            "lftp -u name,{} db.example.com",
            "xfreerdp /u:admin /p:{} /v:db", "wfreerdp /p:{} /v:db", "xfreerdp3 /p:{} /v:db")

    def test_each_program_that_is_known(self):
        self.goes(*self.WAYS)

    def test_there_is_a_way_for_every_row_and_no_other_program_has_its_option(self):
        rows = set()
        for way in self.WAYS:
            with self.subTest(way=way):
                program = scrub._PROGRAM.search(way)
                rows.add(int(program.lastgroup[1:]))
                self.stays(way.replace(program[0], "other", 1).format(self.value))
        self.assertEqual(rows, set(range(len(scrub._COMMANDS))))

    def test_those_that_are_known_by_a_name_or_an_address(self):
        for way in ("psql postgresql://app:{}@db.example.com/shop", "PGPASSWORD={} psql -h db s",
                    'psql "host=db user=app password={}"', "wget --user=a --password={} https://x",
                    "wget --http-password={} https://x.y", "redis-cli --pass {} ping",
                    "mysql --password={} shop", "mount -o username=a,password={} //db/s /mnt",
                    "plink -ssh user@db -pw {}", "cmdkey /add:db /user:a /pass:{}"):
            with self.subTest(way=way):
                self.assertEqual(one(way.format(self.value)), way.format(PASSWORD))

    def test_a_prompt_and_another_program_can_stand_in_front(self):
        self.goes("$ mysql -uroot -p{}", "user@db:~$ mysql -uroot -p{}",
                  "[root@db ~]# mysql -p{}", "PS C:\\> mysql.exe -uroot -p{}",
                  "% sudo mysql -uroot -p{}", "> /usr/bin/mysql -p{}",
                  "docker exec -it db mysql -uroot -p{}", "kubectl exec db -- mysql -p{} shop",
                  "Please run mysql -uroot -p{} again", "mysq1 -uroot -p{}", "Idapsearch -w {}")
        self.stays(f"my-mysql -p{self.value}", f"mysql2 -p{self.value}", f"x.mysql -p{self.value}")

    def test_quotation_marks(self):
        self.goes("mysql -uroot -p'{}' shop", 'mysql -uroot -p"{}"',
                  "curl -u 'name:{}' https://x.y", 'curl -u "name:{}" https://x.y',
                  "smbclient -U 'SHOP\\name%{}' //db/s", "sshpass -p '{}' ssh user@db",
                  "sshpass -p \u2018{}' ssh user@db", "curl -u a: {} x")
        self.assertEqual(one("sshpass -p 'north26! shelves' ssh user@db"),
                         f"sshpass -p '{PASSWORD}' ssh user@db")
        self.assertEqual(one("the password is \u201cnorth26! shelves\u201d now"),
                         f"the password is \u201c{PASSWORD}\u201d now")
        # No form goes across a mark.
        self.stays(f'the password is "{KEY} {made.run(self.r, 12)}"')
        # The next one of its kind can belong to something else.
        self.assertEqual(one(f"mysql -p'{self.value} {'shop ' * 30}'"),
                         f"mysql -p'{PASSWORD} {'shop ' * 30}'")
        self.assertEqual(one("smbclient -U 'name%north26!x ' //db/s"),
                         f"smbclient -U 'name%{PASSWORD} ' //db/s")

    def test_the_same_option_of_other_programs(self):
        self.stays("docker run -p 8080:80 nginx", "docker run --name mysql -p 13306:3306 shop",
                   "docker run -u 1000:1000 -p8080:8080 shop-2026", "mkdir -p src/dest",
                   "mkdir -p src/dest-2026", "ssh -p 2222 user@db", "cp -p notes-2026.md b-2026",
                   "sort -u names-2026.txt", "nmap -p 8000-9000 db", "git push -u origin s-2026",
                   "patch -p1 < repair-2026.patch", "python3 -u count_2026.py",
                   "id -u www-data-2026", "chown -R shop:shop2026-web src")

    def test_what_a_known_program_is_given_beside_the_password(self):
        self.stays("mysql -uroot -p", "mysql -uroot -p shop_2026", "mysql -hshop-db-2026 -uroot",
                   "mysql -P 33060 -uroot-2026", "curl -u name: https://example.com/shop-2",
                   "curl -o shop-2026.tar.gz https://example.com", "redis-cli -h cache-2026",
                   "curl https://example.com/a:b-2026", "zip -r shop-2026.zip a",
                   "sshpass -e ssh user@db-2026", "sshpass -f shop-2026.txt ssh user@db",
                   "mysql -p$SHOP_PASSWORD_2", "mysql -p${SHOP_2}", 'mysql -p"$SHOP_2"',
                   "curl -u name:$SHOP_2 https://x.y", "sshpass -p <shop-2026> ssh user@db",
                   "docker compose -p shop-2026 up", "mysql -ptest26", "7z a shop-2026.7z -pshop")

    def test_the_next_command_is_another_one(self):
        self.stays("docker login example.com mysql -p shop_2026")  # two windows beside each other
        self.stays("mysql -uroot shop && tar -pshop-2026", "mysql -uroot shop | sort -pshop-2026",
                   "mysql -uroot shop || echo -pshop-2026", "mysql shop; tar -pshop-2026")
        first, second = self.value, self.passwords["made by a program"]
        self.assertEqual(one(f"mysqldump -p{first} a | mysql -p{second} b"),
                         f"mysqldump -p{PASSWORD} a | mysql -p{PASSWORD} b")
        self.assertEqual(one(f"mysql -p{first} docker login -p {second}"),
                         f"mysql -p{PASSWORD} docker login -p {PASSWORD}")


class TheMiddleOfAPrivateKey(Case):
    def test_three_whole_lines_tell_what_they_are(self):
        _, *lines, short, _ = made.private_key(self.r, 6)
        self.assertEqual(cleaned(["key.pem", *lines, ":"]), ["key.pem", *[KEY] * 6, ":"])
        self.assertEqual(cleaned([f"  {line} " for line in lines[:3]]), [f"  {KEY} "] * 3)
        self.stays(*lines[:2], short)
        ends = f"{made.run(self.r, 62)}=="
        self.assertEqual(cleaned([*lines[:2], ends]), [KEY] * 3)
        for length, stays in ((59, True), (60, False), (76, False), (77, True)):
            rows = [made.run(self.r, length) for _ in range(3)]
            with self.subTest(length=length):
                self.assertEqual(cleaned(rows), rows if stays else [KEY] * 3)

    def test_the_numbers_of_an_editor_and_another_window_can_come_between(self):
        _, *lines, _, _ = made.private_key(self.r, 4)
        others = ["12", "Inbox", "Notes"]
        shown = list(itertools.chain(*([line, *others] for line in lines)))
        self.assertEqual(cleaned(shown), [KEY, *others] * 4)
        apart = list(itertools.chain(*([line, *others, "Mail"] for line in lines)))
        self.assertEqual(cleaned(apart), apart)
        apart = [*lines[:3], *others, "Mail", lines[3]]
        self.assertEqual(cleaned(apart), [*[KEY] * 3, *apart[3:]])
        apart = [*lines[:2], *others, "Mail", *lines[2:], lines[0]]
        self.assertEqual(cleaned(apart), [*apart[:6], KEY, KEY, KEY])

    def test_what_else_is_as_long(self):
        self.stays(*(made.hexadecimal(self.r, 64) for _ in range(5)))
        self.stays(*(made.hexadecimal(self.r, 64).upper() for _ in range(5)))
        self.stays(*(f"/srv/{'shelves/' * 7}{number}/A" for number in range(5)))
        self.stays(*(f"{made.run(self.r, 64)}  {name}" for name in ("a.txt", "b.txt", "c.txt")))

    def test_what_stands_behind_the_end_of_another_key_is_counted_by_itself(self):
        first, *lines, last = made.private_key(self.r, 3)
        rest = [made.run(self.r, 64) for _ in range(3)]
        self.assertEqual(cleaned([first, *lines, last, *rest[:2]]),
                         [first, *[KEY] * 4, last, *rest[:2]])
        self.assertEqual(cleaned([first, *lines, last, *rest]),
                         [first, *[KEY] * 4, last, *[KEY] * 3])


class ASecondTime(Case):
    """What went through it once goes through it again unchanged."""

    def test_whatever_stands_beside_and_below_each_other(self):
        lines = [made.run(self.r, 64) for _ in range(4)]
        pieces = [*self.passwords.values(), "Password", "Password:", "password", "pw: ", "Pass: ",
                  "the password is ", " for the shop", ": ", " - ", " / ", "login admin", "mysql ",
                  "-p", " -p ", "curl -u a:", "sshpass -p ", "'", '"', "sunshine", *lines,
                  "blue horse lamp tree", "\u2022" * 8, PASSWORD, KEY, TOKEN, ACCOUNT, "OPS-311",
                  " ", "Notes", "2026-03-14", ".", "!", "(", ")", "[sudo] ", "northshelves"]
        for _ in range(4000):
            page = ["".join(self.r.choices(pieces, k=self.r.randrange(1, 5)))
                    for _ in range(self.r.randrange(1, 7))]
            for known in ((), ["northshelves", "sunshine"]):
                found = cleaned(page, known)
                self.assertEqual(len(found), len(page))
                self.assertEqual(cleaned(found, known), found, page)


class HowLongItTakes(Case):
    """No line takes long, whatever stands in it."""

    LONG, quick = test_scrub.TheTime.LONG, test_scrub.TheTime.quick

    def test_a_line_that_nearly_has_one_of_these_forms(self):
        for piece in ("pw:", "pw ", "password is ", "password for a ", "password for a.b ",
                      "password (", "password a", "pw:a1b2c3d4", "login a / ", "login a b c d",
                      "user a", "access-", "mysql ", "mysql -p", "mysql -p'", "curl -u ",
                      "curl -uuuuuuuuu", "curl -u a:", "net -U a%", "docker login -p ", "a.",
                      "a1.", "a@", "a1@b.", "a-", "1.", "a=b", "* ", "'a", "correct ",
                      "password: abc ", "[sudo] password for ", "TestA", "PASS: a_",
                      "xfreerdp /p:"):
            line = (piece * (self.LONG // len(piece) + 1))[:self.LONG]
            for front in ("", "password ", "mysql -p"):
                with self.subTest(piece=piece, front=front):
                    self.quick([front + line])
            with self.subTest(piece=piece):
                self.quick(["Password:", line])

    def test_a_value_that_is_too_long_for_a_password_is_none(self):
        long = "aB3-" * (scrub.MOST // 4)
        for way in ("the password is {}", "mysql -p{}", "mysql -p'{}'", "login a / {}"):
            with self.subTest(way=way):
                self.assertEqual(one(way.format(long)), way.format(PASSWORD))
                # The sign behind the last one that counts can be one that closes a value.
                self.stays(way.format(f"{long}x"), way.format(f"{long}.{long}"))
        self.assertEqual(cleaned(["Password", long]), ["Password", PASSWORD])
        self.assertEqual(cleaned(["Password", f"{long}x"]), ["Password", f"{long}x"])

    def test_many_lines_with_names_and_passwords(self):
        for lines in (["Password:"], ["Password:", self.value], ["Password", "a"], [self.value],
                      ["Password:", "blue horse lamp tree"], ["pass"], [made.run(self.r, 64)],
                      [made.run(self.r, 64), "a", "b", "c", "d"]):
            with self.subTest(first=lines[0][:9], lines=len(lines)):
                self.quick(lines * (5000 // len(lines)))


class TheForms(Case):
    def test_each_has_a_name_of_its_own(self):
        """By it whoever counts what is left out of real records tells them apart."""
        found = set()
        marked = scrub._marked

        def looked_at(line, spans):
            found.update(form.name for *_, form in spans)
            return marked(line, spans)

        with mock.patch.object(scrub, "_marked", side_effect=looked_at):
            for lines in ([f"pw: {self.value}"], ["Password: sunshine"],
                          [f"login a / {self.value}"], [f"mysql -p{self.value}"],
                          ["Password", self.value], [made.run(self.r, 64) for _ in range(3)]):
                cleaned(lines)
        self.assertEqual(sorted(found), [
            "below its name", "block of a key", "password of a command", "said of a login",
            "said of a password", "words as a password"])


if __name__ == "__main__":
    unittest.main()
