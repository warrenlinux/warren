/*
 * For the tests of the build alone, never installed: the user who builds has
 * nologin as the login shell and no home directory, and sshd takes both from
 * the user database.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <pwd.h>

static char shell[] = "/bin/sh";
static char home[] = TESTHOME;

struct passwd *getpwnam(const char *name)
{
	struct passwd *(*next)(const char *) = dlsym(RTLD_NEXT, "getpwnam");
	struct passwd *pw = next(name);

	if (pw) {
		pw->pw_shell = shell;
		pw->pw_dir = home;
	}
	return pw;
}

struct passwd *getpwuid(uid_t uid)
{
	struct passwd *(*next)(uid_t) = dlsym(RTLD_NEXT, "getpwuid");
	struct passwd *pw = next(uid);

	if (pw) {
		pw->pw_shell = shell;
		pw->pw_dir = home;
	}
	return pw;
}
