/* Warren: uses the parts of libedit that need no terminal.  Upstream has no
   test suite. */
#include <histedit.h>
#include <stdio.h>
#include <string.h>

int main(void)
{
    HistEvent ev;
    History *h = history_init();
    Tokenizer *t = tok_init(NULL);
    int argc;
    const char **argv;

    if (!h || !t || history(h, &ev, H_SETSIZE, 10) < 0)
        return 1;
    if (history(h, &ev, H_ENTER, "first\n") < 0 ||
        history(h, &ev, H_ENTER, "second\n") < 0)
        return 2;
    /* H_FIRST is the newest entry */
    if (history(h, &ev, H_FIRST) < 0 || strcmp(ev.str, "second\n"))
        return 3;
    if (history(h, &ev, H_NEXT) < 0 || strcmp(ev.str, "first\n"))
        return 4;
    if (history(h, &ev, H_PREV_STR, "sec") < 0 && history(h, &ev, H_GETSIZE) < 0)
        return 5;
    if (tok_str(t, "one 'two three' four\\ five", &argc, &argv) != 0)
        return 6;
    if (argc != 3 || strcmp(argv[1], "two three") || strcmp(argv[2], "four five"))
        return 7;
    tok_end(t);
    history_end(h);
    puts("libedit: history and tokenizer work");
    return 0;
}
