"""A door locked from both sides, and a suite nobody ran.

Three defects, all of them found by one benchmark rather than reasoned
about, and all three in the gap between two parts that each behaved
correctly on its own.

`drydock-look /rooms` was refused twice over. The confiner reads every
argument that is not a switch as a filesystem path, resolves it, and
refuses anything landing outside the project - so `/rooms` was the
directory `/rooms` at the root of the disk. The worker then tried
`drydock-look rooms/`, which the confiner allowed because it is inside
the project and the tool refused because a route has to begin with `/`.
Four of that run's six look calls went on the attempt, and three of the
site's four pages were never seen by anybody.

The suite went the same way. An item on a greenfield job is verified by
the build, because the baseline had no tests. `verify` read that as "this
project has no tests" and returned the build's verdict - so the moment
the engineer wrote a suite, the suite stopped being the thing that had to
pass. One run recorded `tests_run: 0` and "compiles" for a project whose
own `npm test` passes fourteen tests, and the acceptance for an entire
website was that its static site generator exited 0.

And the critic was shown the front door of a four-page site and asked
what it thought of the site.

What is pinned here: the route rule is one rule read by both ends of the
door, it refuses everything a path traversal is spelt as, the exemption
is one command's arguments and not a loosening of the fence, a build
item runs a real suite when there is one without running it twice, and
every look says which pages it establishes anything about and which it
does not.
"""

import inspect
import re
import subprocess
import tempfile
from pathlib import Path
from typing import ClassVar

import pytest

from drydock import confine, critic, engineer, look, orchestrate, preview, verify
from drydock.models import Baseline, Check
from drydock.route import LOOK, is_route, slug
from drydock.skills import builtin


def flat(text: str) -> str:
    """One line, so an assertion is not a claim about where it wraps."""
    return " ".join(text.split())


# --------------------------------------------------------------------------
# The rule itself
# --------------------------------------------------------------------------


class TestWhatCountsAsARoute:
    @pytest.mark.parametrize(
        "said",
        [
            "/",
            "/rooms",
            "/rooms/",
            "/dining/menus",
            "/a/b/c.html",
            "/rooms?guests=2",
            "/a-b_c.~d",
            "/visit?a=1&b=%20",
        ],
    )
    def test_a_page_of_the_project(self, said):
        assert is_route(said) is True

    @pytest.mark.parametrize(
        "said",
        [
            "rooms/",  # the spelling the worker fell back to
            "rooms",
            "",
            ".",
            "../rooms",
        ],
    )
    def test_anything_not_beginning_with_a_slash(self, said):
        assert is_route(said) is False


class TestItRefusesEveryWayUpwards:
    @pytest.mark.parametrize(
        "said",
        [
            "/..",
            "/../",
            "/../etc/passwd",
            "/a/..",
            "/a/../b",
            "/a/../../etc/passwd",
            "/rooms/../../../../etc/shadow",
            "/a/b/../../../c",
        ],
    )
    def test_a_dot_dot_segment(self, said):
        """The pattern this replaced had a comment saying `..` was refused
        and a character class that allowed it: `.` and `/` were both in
        it, so `/../../etc` matched."""
        assert is_route(said) is False

    @pytest.mark.parametrize(
        "said",
        [
            "/a%2e%2e/b",
            "/%2e%2e/etc",
            "/%2E%2E%2Fetc",
            "/a%2f..%2fb",
            "/%2fetc%2fpasswd",
        ],
    )
    def test_a_dot_dot_spelt_as_an_escape(self, said):
        """A percent escape in the path is refused outright rather than
        decoded and re-checked, because every decode is another chance to
        disagree with whoever decodes it next."""
        assert is_route(said) is False

    def test_an_escape_is_still_allowed_in_the_query(self):
        """Where it is ordinary and cannot become a path segment."""
        assert is_route("/search?q=%20two%20words") is True

    @pytest.mark.parametrize(
        "said",
        [
            "/a/./b",
        ],
    )
    def test_a_single_dot_segment_is_harmless(self, said):
        """It goes nowhere. Refusing it would buy nothing and `.` has to
        stay in the class for `/a/b/c.html`."""
        assert is_route(said) is True


class TestItRefusesEverythingThatIsNotThisSite:
    @pytest.mark.parametrize(
        "said",
        [
            "http://elsewhere/",
            "https://elsewhere/x",
            "file:///etc/passwd",
            "//evil.example.com/x",
            "///evil",
            "/x:8080",
            "/user@host",
            "localhost:3000/x",
        ],
    )
    def test_a_scheme_a_host_or_a_port(self, said):
        """A browser pointed somewhere else is the one way this command
        could reach anything but the preview it started."""
        assert is_route(said) is False

    def test_a_protocol_relative_url_is_the_one_that_looks_like_a_path(self):
        """`//host/path` is a host. It is the only refusal here that a
        character class alone would have let through."""
        assert is_route("//evil.example.com/rooms") is False
        assert is_route("/evil.example.com/rooms") is True  # one slash: a path

    @pytest.mark.parametrize(
        "said",
        [
            "/a b",
            "/a\tb",
            "/a\nb",
            "/a\rb",
            "/a\0b",
            " /a",
            "/a ",
            "/a\\b",
            "/a|b",
            "/a;b",
            "/a$b",
            "/a`b",
            "/a>b",
            "/a&b",
            "/a'b",
            '/a"b',
        ],
    )
    def test_anything_two_readers_could_read_as_two_things(self, said):
        assert is_route(said) is False

    def test_it_does_not_crash_on_what_is_not_a_string(self):
        for nonsense in (None, 7, [], {}, b"/rooms"):
            assert is_route(nonsense) is False


class TestWhereThePicturesGo:
    def test_the_home_page_keeps_the_top(self):
        """Everything that already reads pictures looks there."""
        assert slug("/") == ""

    def test_every_other_route_gets_its_own(self):
        assert slug("/rooms") == "rooms"
        assert slug("/rooms/") == "rooms"
        assert slug("/a/b") == "a-b"

    def test_the_query_is_not_part_of_the_directory(self):
        assert slug("/visit?x=1") == "visit"

    def test_it_cannot_name_a_directory_outside_itself(self):
        """Belt and braces: `is_route` has already refused these, and a
        name that escapes would be the one that mattered."""
        for said in ("/../x", "/a/../../b", "/..%2f.."):
            assert "/" not in slug(said)
            assert ".." not in slug(said)


# --------------------------------------------------------------------------
# The confiner: one command's arguments, and nothing else
# --------------------------------------------------------------------------


@pytest.fixture
def project():
    root = Path(tempfile.mkdtemp()).resolve()
    (root / "rooms").mkdir()
    (root / "src").mkdir()
    return root


def allowed(command: str, root: Path) -> bool:
    return confine._shell_offence(command, root) is None


class TestTheLookToolMayBeGivenARoute:
    def test_the_case_that_was_refused(self, project):
        assert allowed(f"{LOOK} /rooms", project)

    def test_the_home_page_with_no_argument(self, project):
        assert allowed(LOOK, project)

    def test_several_routes_at_once(self, project):
        assert allowed(f"{LOOK} /rooms /dining/ /visit", project)

    def test_a_route_that_matches_nothing_on_disk(self, project):
        """`/dining` is not a directory here, and that is the point: it
        is an address on the project's own server, not a file."""
        assert not (project / "dining").exists()
        assert allowed(f"{LOOK} /dining", project)

    def test_a_relative_path_inside_the_project_still_works(self, project):
        """It is not a route, so it is judged as a path - and it is one
        that lands inside, which it always was."""
        assert allowed(f"{LOOK} rooms", project)


class TestTheFenceIsNotLoosened:
    @pytest.mark.parametrize(
        "command",
        [
            "cat /rooms",
            "cat /etc/passwd",
            "ls /rooms",
            "head /etc/hosts",
            "grep x /etc/passwd",
            "find / -name id_rsa",
            "sed -n 1p /etc/passwd",
        ],
    )
    def test_another_command_given_the_same_argument(self, command, project):
        """The exemption is one command name. Every other command's
        arguments are still resolved and still have to land inside."""
        assert not allowed(command, project)
        assert "outside this project" in confine._shell_offence(command, project)

    @pytest.mark.parametrize(
        "command",
        [
            "curl /rooms",
            "wget /rooms",
            "nc localhost 80",
            "ssh host",
            "chmod 777 /",
        ],
    )
    def test_a_command_that_was_never_allowed(self, command, project):
        assert not allowed(command, project)

    @pytest.mark.parametrize(
        "argument",
        [
            "/../../etc/passwd",
            "//evil.example.com/x",
            "/a%2e%2e/b",
            "/etc/../etc/passwd",
        ],
    )
    def test_the_look_tool_given_something_that_is_not_a_route(self, argument, project):
        """It falls through to being judged as a path, and a path that
        lands outside is refused exactly as it was before."""
        assert not allowed(f"{LOOK} {argument}", project)

    def test_a_url_is_stopped_by_the_tool_rather_than_by_the_hook(
        self, project, monkeypatch, capsys
    ):
        """Said plainly because it is the one that looks like a hole and
        is not. `http://elsewhere/` has no leading slash, so the hook
        reads it as a relative filename, resolves it inside the project
        and has no reason to refuse it - it is a path that goes nowhere.
        What must never happen is the browser being pointed at it, and
        that is the tool's refusal, which runs before anything starts."""
        assert allowed(f"{LOOK} http://elsewhere/", project)
        monkeypatch.delenv("DRYDOCK_LOOK_KEY", raising=False)
        look.main(["http://elsewhere/"])
        out = capsys.readouterr().out
        assert out.startswith("NOT LOOKED")
        assert "is not a path on this project" in out
        assert is_route("http://elsewhere/") is False

    def test_a_route_cannot_smuggle_a_second_command(self, project):
        for command in (
            f"{LOOK} /rooms && cat /etc/passwd",
            f"{LOOK} /rooms; cat /etc/passwd",
            f"{LOOK} /rooms | cat /etc/passwd",
        ):
            assert not allowed(command, project)

    def test_a_route_cannot_carry_a_substitution(self, project):
        for command in (
            f"{LOOK} /$(whoami)",
            f"{LOOK} /`whoami`",
            f"{LOOK} /${{HOME}}",
            f"{LOOK} /rooms > /etc/passwd",
        ):
            assert not allowed(command, project)

    def test_the_absolute_path_refusal_still_works_for_the_look_tool(self, project):
        """A path is still a path when it is not a route: this one has a
        space in it, so it is not a route, and it is outside."""
        assert not allowed(f'{LOOK} "/etc/some file"', project)

    def test_one_name_decides_it(self):
        source = inspect.getsource(confine._one_command)
        assert "looking = name == LOOK" in source
        assert "if looking and is_route(word):" in source


class TestOneRuleReadByBoth:
    def test_the_hook_and_the_tool_import_the_same_one(self):
        assert (
            "from .route import LOOK, WEB, is_route, is_url"
            in Path("src/drydock/confine.py").read_text()
        )
        assert (
            "from .route import is_route, slug"
            in Path("src/drydock/look.py").read_text()
        )

    def test_the_old_pattern_is_gone(self):
        """Two rules for one question is how this defect existed."""
        assert "PATH_ONLY" not in Path("src/drydock/look.py").read_text()

    def test_the_name_is_said_once(self):
        """`confine` is a hook on every tool call and `engines` is the
        whole worker stack, so the name lives where both can import it
        for nothing."""
        from drydock import engines

        assert engines.LOOK == confine.LOOK == LOOK
        assert LOOK in confine.ALLOWED

    def test_the_validator_costs_the_hook_nothing(self):
        """It is imported on every tool call, so it may not drag the
        worker stack behind it."""
        source = Path("src/drydock/route.py").read_text()
        assert "import re" in source
        for heavy in ("preview", "probe", "shot", "subprocess", "urllib"):
            assert f"import {heavy}" not in source


class TestTheToolAgreesWithTheHook:
    def test_what_the_hook_passes_the_tool_accepts(self, project, monkeypatch, capsys):
        """A route the confiner lets through must not then be refused by
        the tool for being spelt wrongly. That disagreement is the whole
        defect."""
        monkeypatch.delenv("DRYDOCK_LOOK_KEY", raising=False)
        for said in ("/rooms", "/dining/", "/a/b/c.html"):
            assert allowed(f"{LOOK} {said}", project)
            look.main([said])
            out = capsys.readouterr().out
            # It gets as far as the budget, which is the first thing past
            # the argument check.
            assert "is not a path on this project" not in out

    def test_what_the_tool_refuses_says_why_in_full(self, monkeypatch, capsys):
        monkeypatch.delenv("DRYDOCK_LOOK_KEY", raising=False)
        look.main(["/../etc"])
        out = capsys.readouterr().out
        assert "NOT LOOKED" in out
        assert "no scheme, host, port or `..`" in out


# --------------------------------------------------------------------------
# Several routes, and saying which
# --------------------------------------------------------------------------


class TestTheLookToolTakesSeveralRoutes:
    def test_there_is_a_cap_on_one_command_line(self):
        assert look.AT_ONCE == 6

    def test_over_the_cap_is_refused_before_anything_starts(self, monkeypatch, capsys):
        monkeypatch.delenv("DRYDOCK_LOOK_KEY", raising=False)
        look.main([f"/p{n}" for n in range(look.AT_ONCE + 1)])
        out = capsys.readouterr().out
        assert "NOT LOOKED" in out
        assert f"{look.AT_ONCE} is the most this takes" in out

    def test_one_bad_route_refuses_the_whole_line(self, monkeypatch, capsys):
        """Not "the good ones were looked at and one was not" - the
        command was not understood, so nothing is claimed."""
        monkeypatch.delenv("DRYDOCK_LOOK_KEY", raising=False)
        look.main(["/rooms", "/../etc"])
        out = capsys.readouterr().out
        assert "NOT LOOKED" in out
        assert "is not a path on this project" in out

    def test_the_same_page_twice_is_one_page(self):
        source = inspect.getsource(look.main)
        assert 'if path.rstrip("/") not in [p.rstrip("/") for p in seen_already]' in (
            source
        )

    def test_a_page_costs_a_look_rather_than_an_invocation(self):
        """Otherwise one call could photograph six pages against a budget
        of two, and the budget exists to bound browser launches.

        In `privileged` since the looking moved: when it is delegated
        the tally belongs to whoever does the work."""
        source = inspect.getsource(look.privileged)
        at = source.index("for path in paths:\n        nth = budget.one_more()")
        assert "if nth > budget.limit:" in source[at : at + 400]
        assert "not_looked_at.append(path)" in source[at : at + 400]

    def test_it_says_which_pages_it_establishes_anything_about(self):
        source = inspect.getsource(look.privileged)
        assert '"ROUTES"' in source
        assert "looked at:" in source
        assert "not looked at:" in source

    def test_a_page_it_could_not_reach_is_named_rather_than_inferred(self):
        source = flat(inspect.getsource(look.privileged)).replace('" "', "")
        assert "Say so in your report rather than describing them" in source

    def test_nothing_looked_at_still_says_not_looked(self):
        """The heading is the contract. A worker that sees anything else
        at the top of this output has been told something was
        established."""
        source = inspect.getsource(look.privileged)
        assert "if not looked_at:" in source
        assert "return _said_not_looked(" in source[source.index("if not looked_at:") :]

    def test_each_route_photographs_into_its_own_directory(self):
        source = inspect.getsource(look._one_page)
        assert "if slug(path):" in source
        assert "into = into / slug(path)" in source

    def test_the_pictures_are_named_where_they_actually_are(self):
        """A report that says to open `.drydock-look/desktop.png` for a
        picture at `.drydock-look/rooms/desktop.png` is an unopenable
        path in a sentence telling you to open it."""
        source = inspect.getsource(look._photograph)
        assert (
            'where = OUR_LOOK if into.name == OUR_LOOK else f"{OUR_LOOK}/{into.name}"'
            in (source)
        )

    def test_a_second_route_s_pictures_are_found_on_a_retry(self):
        source = inspect.getsource(orchestrate._one_item)
        assert 'any(looked.rglob("*.png"))' in source


class TestFindingTheOtherPages:
    def _page(self, body: str) -> str:
        return f"<html><body>{body}</body></html>"

    def _serve(self, monkeypatch, html: str, content_type: str = "text/html"):
        class Answer:
            headers: ClassVar[dict] = {"Content-Type": content_type}

            def read(self, _n=None):
                return html.encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        monkeypatch.setattr(
            "urllib.request.urlopen", lambda *a, **k: Answer(), raising=False
        )

    def test_it_reads_the_links_the_page_makes(self, monkeypatch):
        self._serve(
            monkeypatch,
            self._page('<a href="/rooms/">R</a><a href="/dining/">D</a>'),
        )
        assert preview.routes_on("http://x", cap=5) == ["/rooms/", "/dining/"]

    def test_the_home_page_is_never_one_of_them(self, monkeypatch):
        self._serve(monkeypatch, self._page('<a href="/">Home</a><a href="/x">X</a>'))
        assert preview.routes_on("http://x", cap=5) == ["/x"]

    def test_one_page_per_route_however_it_is_spelt(self, monkeypatch):
        self._serve(
            monkeypatch,
            self._page('<a href="/rooms">A</a><a href="/rooms/">B</a>'),
        )
        assert preview.routes_on("http://x", cap=5) == ["/rooms"]

    def test_it_is_capped(self, monkeypatch):
        self._serve(
            monkeypatch,
            self._page("".join(f'<a href="/p{n}">{n}</a>' for n in range(20))),
        )
        assert len(preview.routes_on("http://x", cap=2)) == 2

    def test_a_stylesheet_and_a_favicon_are_not_pages(self, monkeypatch):
        """The first attempt matched any `href` and came back with
        exactly these two."""
        self._serve(
            monkeypatch,
            '<link rel="icon" href="/assets/favicon.svg">'
            '<link rel="stylesheet" href="/assets/aura.css">'
            + self._page('<a href="/rooms/">R</a>'),
        )
        assert preview.routes_on("http://x", cap=5) == ["/rooms/"]

    def test_a_link_straight_to_a_file_is_not_a_page(self, monkeypatch):
        self._serve(
            monkeypatch,
            self._page('<a href="/menu.pdf">M</a><a href="/rooms">R</a>'),
        )
        assert preview.routes_on("http://x", cap=5) == ["/rooms"]

    def test_somewhere_else_is_never_one_of_them(self, monkeypatch):
        self._serve(
            monkeypatch,
            self._page(
                '<a href="https://elsewhere/x">E</a>'
                '<a href="//evil.example.com/y">P</a>'
                '<a href="/../etc/passwd">U</a>'
                '<a href="/rooms">R</a>'
            ),
        )
        assert preview.routes_on("http://x", cap=5) == ["/rooms"]

    def test_a_single_page_site_costs_one_page(self, monkeypatch):
        """Proportional to what is there rather than to what might be."""
        self._serve(monkeypatch, self._page("<p>no links</p>"))
        assert preview.routes_on("http://x", cap=2) == []

    def test_anything_that_is_not_html_is_not_read(self, monkeypatch):
        self._serve(monkeypatch, '{"a":"/rooms"}', content_type="application/json")
        assert preview.routes_on("http://x", cap=2) == []

    def test_a_server_that_does_not_answer_is_not_a_failure(self, monkeypatch):
        def refuse(*a, **k):
            raise OSError("nothing there")

        monkeypatch.setattr("urllib.request.urlopen", refuse, raising=False)
        assert preview.routes_on("http://x", cap=2) == []


class TestTheCriticSeesMoreThanTheFrontDoor:
    def test_it_takes_other_routes(self):
        assert "also" in inspect.signature(critic.look).parameters

    def test_each_one_is_photographed_into_its_own_directory(self):
        source = inspect.getsource(critic.look)
        assert (
            'take(url.rstrip("/") + path, scratch / (slug(path) or "page"))' in source
        )

    def test_a_route_that_will_not_photograph_is_named_not_dropped(self):
        source = inspect.getsource(critic.look)
        assert "missed.append(path)" in source
        assert "not photographed: " in source

    def test_it_is_told_which_page_is_in_which_directory(self):
        source = inspect.getsource(critic.look)
        assert "The pages you have, and where:" in source

    def test_it_is_told_not_to_judge_what_it_was_not_shown(self):
        source = flat(inspect.getsource(critic.look))
        assert "You have not seen these. Do not describe them" in source
        assert "not let them count for or against the item" in source

    def test_a_short_picture_on_any_page_is_still_reported(self):
        source = inspect.getsource(critic.look)
        assert (
            "short = [s.said() for _, p in pages for s in p if not s.whole]" in source
        )

    def test_the_run_decides_how_many_and_it_is_small(self):
        assert orchestrate.CRITIC_ALSO == 2

    def test_they_come_from_the_page_rather_than_from_a_guess(self):
        source = inspect.getsource(orchestrate._show_it)
        assert "preview.routes_on(live.url, cap=CRITIC_ALSO)" in source
        assert "also=also" in source

    def test_which_routes_were_looked_at_is_said_out_loud(self):
        source = inspect.getsource(orchestrate._show_it)
        assert 'on_event("critic", "looking at " + ", ".join(("/", *also)))' in source


# --------------------------------------------------------------------------
# The suite that was never run
# --------------------------------------------------------------------------


GREENFIELD = Baseline(
    builds=True, tests_run=0, tests_failed=0, tests_skipped=0, has_tests=False
)
ESTABLISHED = Baseline(
    builds=True, tests_run=9, tests_failed=0, tests_skipped=0, has_tests=True
)
TEST_OUTPUT = "# tests 14\n# pass 14\n# fail 0\n"
BUILD_OUTPUT = "built 4 pages into dist/\n"


class TestABuildItemStillRunsARealSuite:
    def _run(self, monkeypatch, commands, base=GREENFIELD, passing=True, detail=None):
        ran = []

        def record(name, command, repo, **_kw):
            ran.append((name, command))
            said = detail or (TEST_OUTPUT if name == "tests" else BUILD_OUTPUT)
            return Check(
                name=name, command=command, passed=passing, seconds=0.1, detail=said
            )

        monkeypatch.setattr(verify, "check", record)
        return verify.verify(Path("/x"), "build", base, commands), ran

    AURA: ClassVar[dict] = {
        "build": "npm run build",
        "tests": "npm test",
        "has_tests": True,
    }
    SAME: ClassVar[dict] = {
        "build": "npm test",
        "tests": "npm test",
        "has_tests": True,
    }
    NO_TESTS: ClassVar[dict] = {
        "build": "npm run build",
        "tests": "npm run build",
        "has_tests": False,
    }

    def test_the_case_that_was_measured(self, monkeypatch):
        """A greenfield site whose engineer wrote a suite. The run
        recorded `tests_run: 0` and "compiles"; the suite passes 14."""
        verdict, ran = self._run(monkeypatch, self.AURA)
        assert ("tests", "npm test") in ran
        assert verdict.tests_run == 14
        assert verdict.passed is True

    def test_the_build_still_runs_first(self, monkeypatch):
        """An item verified by its tests must still leave something that
        builds, and that was true before this."""
        _, ran = self._run(monkeypatch, self.AURA)
        assert ran == [("build", "npm run build"), ("tests", "npm test")]

    def test_a_broken_build_still_fails_before_the_suite(self, monkeypatch):
        verdict, ran = self._run(monkeypatch, self.AURA, passing=False)
        assert verdict.passed is False
        assert verdict.reason == "the tests may pass but it no longer builds"
        assert ran == [("build", "npm run build")]

    def test_a_failing_suite_now_fails_the_item(self, monkeypatch):
        """This is the point. It could not fail before, because it never
        ran."""
        verdict, _ = self._run(
            monkeypatch,
            self.AURA,
            detail="# tests 14\n# pass 13\n# fail 1\n",
        )
        assert verdict.passed is False
        assert "1 tests failing" in verdict.reason

    def test_a_build_that_is_the_suite_runs_once(self, monkeypatch):
        """`"build": "npm test"` is what a worker writes when there is
        nothing to compile. Running it twice would be the duplicate this
        must not introduce."""
        verdict, ran = self._run(monkeypatch, self.SAME, detail=TEST_OUTPUT)
        assert len(ran) == 1
        assert verdict.tests_run == 14
        assert verdict.reason == "compiles, 14 tests pass"

    def test_a_project_with_no_tests_is_unchanged(self, monkeypatch):
        """The escape exists for this: demanding a suite here refuses an
        item for something nobody did wrong."""
        verdict, ran = self._run(monkeypatch, self.NO_TESTS)
        assert ran == [("build", "npm run build")]
        assert verdict.passed is True
        assert verdict.reason == "compiles"

    def test_an_established_suite_was_always_run(self, monkeypatch):
        """`needs_suite` was already true there, so this changes nothing
        for a project that had tests before the run started."""
        _, ran = self._run(monkeypatch, self.AURA, base=ESTABLISHED)
        assert ("tests", "npm test") in ran


class TestTheArithmeticIsUntouched:
    def test_a_dropped_count_still_refuses(self):
        source = inspect.getsource(verify.verify)
        assert "the suite reported success but ran 0 tests" in source
        assert "down from" in source

    def test_the_decision_is_the_exit_status(self):
        source = inspect.getsource(verify.verify_build)
        assert "passed=result.passed" in source

    def test_the_escape_asks_whether_there_is_a_suite(self):
        source = inspect.getsource(verify.verify)
        assert 'a_suite = bool(commands.get("has_tests"))' in source
        assert "and not a_suite" in source

    def test_the_per_item_check_still_leaves_the_suite_to_integration(self):
        """Deliberate, and the thing that keeps this from being a second
        run of the same tests on the same tree."""
        source = inspect.getsource(orchestrate._one_item)
        assert 'if item.verify_with == "build" and (build or commands["tests"]):' in (
            source
        )


class TestItWorksOnARealProject:
    """One project on disk, one node process, no model anywhere near it.

    Skipped where the machine cannot actually run a node test suite. It
    was written asserting that two tests were counted and CI counted
    nought - `npm test` there exited 0 in two tenths of a second having
    reported nothing this can parse. A test that asserts a pipeline and
    measures the runner it happens to be sitting on is worse than no
    test: it goes red for a reason that has nothing to do with the
    change in front of it.
    """

    @pytest.fixture
    def built(self, tmp_path):
        (tmp_path / "package.json").write_text(
            '{"name":"x","private":true,"type":"module","scripts":'
            '{"build":"node build.js","test":"node --test tests/a.test.js"}}'
        )
        (tmp_path / "build.js").write_text("console.log('built 1 page');\n")
        (tmp_path / "tests").mkdir()
        (tmp_path / "tests" / "a.test.js").write_text(
            "import test from 'node:test';\n"
            "import assert from 'node:assert';\n"
            "test('one', () => assert.equal(1, 1));\n"
            "test('two', () => assert.equal(2, 2));\n"
        )
        # Can this machine do it at all? Asked by doing it, because every
        # other way of asking - is node installed, which major is it -
        # has already been wrong once here.
        from drydock.parse import read_test_counts

        try:
            said = subprocess.run(
                ["npm", "test"],
                cwd=tmp_path,
                check=False,
                capture_output=True,
                text=True,
                timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            pytest.skip(f"no usable npm here: {exc}")
        ran, _, _ = read_test_counts(said.stdout + said.stderr)
        if ran != 2:
            pytest.skip(
                "this machine's `node --test` does not report a count this "
                f"can read (got {ran} from exit {said.returncode})"
            )
        return tmp_path

    def test_the_suite_runs_and_the_count_is_recorded(self, built):
        from drydock.detect import detect

        chain = detect(built)
        commands = {
            "build": chain.build_command,
            "tests": chain.test_command,
            "has_tests": chain.has_tests,
        }
        assert commands["has_tests"] is True
        assert commands["build"] != commands["tests"]
        verdict = verify.verify(built, "build", GREENFIELD, commands)
        assert verdict.passed is True
        assert verdict.tests_run == 2


class TestSweepingUpAfterSeveralRoutes:
    """The one that killed the first run of a benchmark.

    `sweep` walked the top of `.drydock-look/` calling `unlink` on
    whatever it found, which was right while every picture sat in one
    flat directory. Looking at a second route puts its pictures in a
    directory of its own, and `unlink` on a directory is `Operation not
    permitted`. The sweep runs before the commit, so the run died at the
    end with the site built, four pages rendered and thirty-three tests
    green, and nothing recorded at all.
    """

    def _repo(self, tmp_path):
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        return tmp_path

    def test_a_tree_of_pictures_goes(self, tmp_path):
        from drydock.repo import OUR_LOOK, Repo

        repo = self._repo(tmp_path)
        look = repo / OUR_LOOK
        (look / "rooms").mkdir(parents=True)
        (look / "dining").mkdir()
        (look / "desktop.png").write_bytes(b"x")
        (look / "rooms" / "phone.png").write_bytes(b"x")
        assert Repo(repo).sweep() == [OUR_LOOK]
        assert not look.exists()

    def test_a_flat_directory_still_goes(self, tmp_path):
        from drydock.repo import OUR_LOOK, Repo

        repo = self._repo(tmp_path)
        look = repo / OUR_LOOK
        look.mkdir()
        (look / "desktop.png").write_bytes(b"x")
        assert Repo(repo).sweep() == [OUR_LOOK]
        assert not look.exists()

    def test_nothing_to_sweep_is_not_an_error(self, tmp_path):
        from drydock.repo import Repo

        assert Repo(self._repo(tmp_path)).sweep() == []

    def test_it_does_not_raise_out_of_the_sweep(self, tmp_path):
        """Whatever is in there, the sweep must finish: it runs between
        the work being done and the work being committed."""
        from drydock.repo import OUR_LOOK, Repo

        repo = self._repo(tmp_path)
        look = repo / OUR_LOOK
        (look / "a" / "b" / "c").mkdir(parents=True)
        (look / "a" / "b" / "c" / "deep.png").write_bytes(b"x")
        Repo(repo).sweep()
        assert not look.exists()

    def test_the_project_is_not_touched(self, tmp_path):
        from drydock.repo import OUR_LOOK, Repo

        repo = self._repo(tmp_path)
        (repo / OUR_LOOK / "rooms").mkdir(parents=True)
        (repo / "src").mkdir()
        (repo / "src" / "index.html").write_text("<!doctype html>")
        Repo(repo).sweep()
        assert (repo / "src" / "index.html").exists()


# --------------------------------------------------------------------------
# What a benchmark said was missing
# --------------------------------------------------------------------------


def web_design() -> dict:
    from drydock.skills import discover, load

    for s in discover(builtin()):
        if s.name == "web-design":
            return load(s).sections or {}
    raise AssertionError("web-design is not installed")


class TestTheEngineerIsToldItMayDraw:
    """Four runs of one sentence: two under this skill produced nought and
    two SVGs between them, two without it produced nine and thirteen, and
    three blind judges each named the absence of any image as the first
    thing wrong with ours. Nothing had forbidden drawing - `Write` is
    unconditional and `.svg` is not swept. Nothing had suggested it
    either: the word did not appear in the section the builder reads.
    """

    def test_drawing_is_one_of_the_two_answers(self):
        """It was the only one. There is a fetching command now, and the
        passage names both without ranking them - the point was never
        that drawing wins, it was that it had not been offered."""
        said = flat(web_design()["engineer"])
        assert "there are two answers and they are not ranked" in said
        assert "**You can draw it**" in said

    def test_what_it_writes_is_an_asset_rather_than_a_placeholder(self):
        said = flat(web_design()["engineer"])
        assert "an SVG you write is a real asset and not a" in said
        assert "placeholder" in said

    def test_the_kinds_are_named_without_being_prescribed(self):
        """Named so the option is visible, listed so none of them is the
        instruction."""
        said = flat(web_design()["engineer"])
        # The engineer's own prompt carries the list of kinds now; the
        # skill carries the judgement about which medium suits what.
        assert "Which one is a judgement about the subject" in said
        for kind in ("A real place, object or person", "An idea, a service or a brand"):
            assert kind in said

    def test_a_photograph_is_the_thing_and_a_drawing_is_an_impression(self):
        """The sentence that replaced it, and a better one: it says when
        each medium is right rather than only that both are allowed."""
        said = flat(web_design()["engineer"])
        assert (
            "a photograph is the thing, an illustration is an impression of it" in said
        )

    def test_the_design_section_says_the_same_thing(self):
        """It is the planner's half of the same decision, and it carried
        the sentence that read wider than it was: a hero nobody here can
        build is a photographic one."""
        said = flat(web_design()["design"])
        assert "a layout carried by a hero that somebody draws is not" in said
        assert "a direction you may take rather than a consolation" in said

    def test_the_photograph_is_still_the_one_thing_ruled_out(self):
        said = flat(web_design()["engineer"])
        assert "That rules out the photograph and nothing else" in said

    def test_looking_is_now_offered_rather_than_forbidden(self):
        """It said "do not go looking: there is no network here", and it
        was right while there was none - two workers had spent a hundred
        and fifty minutes between them trying to prove a photograph
        existed. There is a sanctioned way now, and what bounds the cost
        is a budget rather than a prohibition."""
        said = flat(web_design()["engineer"])
        assert "there is no network here" not in said
        assert "if the engineer's instructions gave you the command for it" in said

    def test_nothing_here_prescribes_how_much_or_in_what_manner(self):
        said = flat(web_design()["engineer"])
        at = said.index("**Pictures.**")
        block = said[at : at + 1600]
        assert "they are not ranked" in block
        # No count, no named style, no palette.
        assert not re.search(
            r"\b(one|two|three|four|five|\d+)\s+(svgs?|illustrat)", block, re.IGNORECASE
        )
        for prescribed in ("flat design", "line art", "isometric", "#", "oklch("):
            assert prescribed not in block


class TestTheSelfDirectionAsksWhatCarriesIt:
    def test_there_is_a_fifth_line(self):
        said = flat(engineer.DIRECT_YOURSELF)
        assert "What carries it to the eye, and whether you are going to draw that" in (
            said
        )

    def test_type_is_still_a_real_answer(self):
        """The point is that it is a decision, not a default."""
        said = flat(engineer.DIRECT_YOURSELF)
        assert "Type can carry a page and often should" in said

    def test_it_names_the_failure_it_exists_to_stop(self):
        said = flat(engineer.DIRECT_YOURSELF)
        assert "rather than arriving at type because nothing supplied a photograph" in (
            said
        )

    def test_it_is_still_five_lines_and_not_a_plan(self):
        said = flat(engineer.DIRECT_YOURSELF)
        assert "in five lines" in said

    def test_it_is_still_not_an_acceptance_criterion(self):
        said = flat(engineer.DIRECT_YOURSELF)
        assert "nothing downstream judges the result against it" in said
        assert "does not widen the item" in said

    def test_no_second_worker_was_added_for_it(self):
        source = inspect.getsource(engineer.work)
        for spawning in ("ClaudeCodeEngine(", "pool.submit", "ThreadPoolExecutor"):
            assert source.count(spawning) <= 1


class TestSpaceIsADecision:
    """Three blind judges each wrote the same sentence about ours: the
    right half of the page sits empty, and it reads as unfinished rather
    than as generous. No instruction had asked for that - the only
    spacing guidance in the skill is in `## Design`, which on the straight
    path reaches nobody."""

    def test_it_defends_real_space_first(self):
        said = flat(web_design()["engineer"])
        assert "Room between sections and around a headline is the point" in said

    def test_it_names_the_thing_that_is_not_space(self):
        said = flat(web_design()["engineer"])
        assert (
            "A content column that stops halfway across a wide section because "
            "that is where the words ran out is a different thing" in said
        )

    def test_the_signal_is_a_repeat_rather_than_a_single_gap(self):
        said = flat(web_design()["engineer"])
        assert "when it happens twice on one page" in said

    def test_the_answer_is_left_open(self):
        said = flat(web_design()["engineer"])
        assert (
            "a second column, a drawing, a figure, a different grid, or "
            "genuinely nothing - is yours to decide" in said
        )

    def test_it_prescribes_no_layout(self):
        said = flat(web_design()["engineer"])
        at = said.index("**Space is a decision")
        block = said[at : at + 700]
        for prescribed in ("grid-template", "two-column layout", "sidebar", "px", "%"):
            assert prescribed not in block


class TestTheOnePassRuleSurvives:
    def test_whole_first_then_better(self):
        assert "**Whole first, then better.**" in engineer.PROMPT

    def test_one_pass(self):
        said = flat(engineer.PROMPT)
        assert "One pass." in said
        assert '"could be nicer" is not a defect' in said

    def test_the_gates_are_untouched(self):
        assert orchestrate.GATES == ("verifier", "inspector", "reviewer", "critic")

    def test_the_engineer_still_does_not_count_as_a_look(self):
        said = flat(engineer.LOOKING)
        assert "This is not a check that counts" in said


class TestADevServersOwnFurnitureIsNotThePage:
    """`astro dev` injects `<astro-dev-toolbar>` into every page it
    serves, and a project with no `start` script is served by `astro dev`.
    Confirmed in the rendered DOM: present on an Astro preview, absent on
    a plain static one. Six blind judges across two rounds each named the
    four-icon pill and each discounted it; nothing tells the critic to."""

    def test_the_known_overlays_are_hidden_before_the_picture(self):
        source = Path("src/drydock/shot.py").read_text()
        assert (
            "'astro-dev-toolbar, astro-dev-overlay, vite-error-overlay, "
            "nextjs-portal'" in source
        )
        assert "el.style.display = 'none'" in source

    def test_it_happens_before_the_page_is_measured(self):
        source = Path("src/drydock/shot.py").read_text()
        assert source.index("astro-dev-toolbar") < source.index(
            "const measured = await send"
        )

    def test_it_is_a_named_list_rather_than_a_guess(self):
        """Nothing is hidden for looking like furniture. Only elements
        that belong to a dev server by name."""
        source = Path("src/drydock/shot.py").read_text()
        at = source.index("astro-dev-toolbar")
        block = source[at - 200 : at + 300]
        for sweeping in (
            "[class*=",
            "[id*=",
            "position:fixed",
            "querySelectorAll('*')",
        ):
            assert sweeping not in block


class TestAPreviewIsNotForgottenWhileItIsStillUp:
    """`stop` struck the record off first and unconditionally, and only
    then signalled - and only when `ours` was true. A preview whose own
    shell had already exited, which is what `npm run dev` looks like when
    npm hands off to a daemon, had its note deleted and nothing
    signalled. Measured: `astro dev` on port 4322 outliving the run that
    started it, invisible to `running()`, found with `ps`."""

    def test_the_record_comes_off_last(self):
        source = inspect.getsource(preview.stop)
        assert source.index("_signal_group") < source.index("_strike_off")

    def test_a_port_that_still_answers_keeps_its_record(self):
        source = inspect.getsource(preview.stop)
        assert 'if _answers(int(preview.url.rsplit(":", 1)[1])):' in source
        assert "continue" in source[source.index("_answers(int(preview.url") :]

    def test_a_malformed_url_does_not_take_the_stop_down(self):
        source = inspect.getsource(preview.stop)
        assert "with contextlib.suppress(ValueError, IndexError):" in source

    def test_what_it_signals_is_unchanged(self):
        """The group, not the process: these are started with shell=True
        and the pid belongs to the shell."""
        source = inspect.getsource(preview.stop)
        assert "_signal_group(preview.process, signal.SIGTERM)" in source
        assert "_signal_group(preview.process, signal.SIGKILL)" in source

    def test_the_count_still_reports_what_was_signalled(self):
        source = inspect.getsource(preview.stop)
        assert "stopped += 1" in source
