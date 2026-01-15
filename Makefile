.PHONY: up down logs test clean build help

# Default target
.DEFAULT_GOAL := help

help: ## Show this help message
	@echo "Available targets:"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-15s\033[0m %s\n", $$1, $$2}'

up: ## Start the service with docker-compose
	docker-compose up -d
	@echo "Service started at http://localhost:8000"
	@echo "Health check: http://localhost:8000/health/live"

down: ## Stop and remove containers
	docker-compose down

logs: ## Tail service logs
	docker-compose logs -f api

build: ## Build Docker image
	docker-compose build

test: ## Run tests
	@echo "Running tests..."
	@if [ -d "tests" ] && [ -f "tests/test_api.py" ]; then \
		docker-compose exec api python -m pytest tests/ -v; \
	else \
		echo "Tests not implemented yet"; \
	fi

clean: ## Clean up containers, volumes, and data
	docker-compose down -v
	rm -rf data/

restart: down up ## Restart the service

status: ## Check service status
	@docker-compose ps
	@echo ""
	@echo "Testing health endpoints..."
	@curl -s http://localhost:8000/health/live || echo "Service not running"

shell: ## Open shell in running container
	docker-compose exec api /bin/bash

metrics: ## Display Prometheus metrics
	@curl -s http://localhost:8000/metrics 2>/dev/null || echo "Metrics not enabled or service not running"
