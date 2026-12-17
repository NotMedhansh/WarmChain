.PHONY: test local web build deploy loadtest teardown

test:            ## unit tests (no AWS needed)
	cd backend && python -m pytest -q

local:           ## run the backend on your laptop, no AWS (admin token: local-demo)
	python local/server.py

web:             ## run the frontend against VITE_API_URL (defaults to the local backend)
	cd frontend && npm install && npm run dev

build:
	sam build

deploy: build    ## first time: asks questions, saves answers to samconfig.toml (git-ignored)
	sam deploy --guided

loadtest:        ## make loadtest API=https://... TOKEN=...
	python loadtest/run.py --api $(API) --token $(TOKEN)

teardown:        ## deletes every AWS resource in the stack
	sam delete
