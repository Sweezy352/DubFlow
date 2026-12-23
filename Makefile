.PHONY: test infra-up infra-down

test:
	sh scripts/test.sh

infra-up:
	sh scripts/infra.sh up

infra-down:
	sh scripts/infra.sh down
