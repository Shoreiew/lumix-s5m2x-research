CC ?= cc
CFLAGS ?= -std=c11 -Wall -Wextra -Werror -pedantic -O2
SOURCES = core.c $(wildcard plugins/*.c)

.PHONY: check
check: test-core demo
	./test-core
	./demo

test-core: test.c $(SOURCES) lumix.h
	$(CC) $(CFLAGS) -I. test.c $(SOURCES) -o $@

demo: demo.c $(SOURCES) lumix.h
	$(CC) $(CFLAGS) -I. demo.c $(SOURCES) -o $@
