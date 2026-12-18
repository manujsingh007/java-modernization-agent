PY ?= python3
SAMPLE = samples/legacy-inventory

.PHONY: install test test-fast analyze baseline run eval clean

install:
	$(PY) -m pip install -e ".[dev]"

test-fast:            ## unit tests, no Maven
	$(PY) -m pytest -m "not integration"

test:                 ## everything, including real Maven builds
	$(PY) -m pytest

analyze:              ## findings and refactoring plan for the sample project
	cd $(SAMPLE) && mvn -B -q test
	$(PY) -m modernizer analyze $(SAMPLE)

baseline:             ## rule-based baseline, no LLM needed
	$(PY) -m modernizer run $(SAMPLE) --strategy rules

run:                  ## LLM run (needs GEMINI_API_KEY)
	$(PY) -m modernizer run $(SAMPLE) --strategy gemini

eval:                 ## compare strategies (needs GEMINI_API_KEY)
	$(PY) -m modernizer eval $(SAMPLE) --strategies rules,gemini --repeats 3

clean:
	rm -rf runs .pytest_cache $(SAMPLE)/target
