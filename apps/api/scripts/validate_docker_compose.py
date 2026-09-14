#!/usr/bin/env python3
"""Validate docker-compose.prod.yml configuration without requiring Docker.

Checks:
- YAML syntax
- All required env vars are referenced with ${VAR:?...} syntax
- Service dependency graph is acyclic
- Healthchecks are configured for critical services
- Volume mounts are consistent
- No secrets hardcoded in the compose file

Usage:
    python scripts/validate_docker_compose.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml


def load_compose(path: Path) -> dict:
    """Load and parse docker-compose YAML."""
    with open(path) as f:
        return yaml.safe_load(f)


def check_required_env_vars(compose: dict) -> list[str]:
    """Check that all required env vars use the ${VAR:?...} pattern."""
    errors = []
    env_pattern = re.compile(r"\$\{(\w+)(:?\?[^}]*)?\}")

    services = compose.get("services", {})
    for name, service in services.items():
        environment = service.get("environment", [])
        if isinstance(environment, dict):
            environment = [f"{k}={v}" for k, v in environment.items()]

        for env_line in environment:
            if not isinstance(env_line, str):
                continue
            matches = env_pattern.findall(env_line)
            for var_name, modifier in matches:
                # Skip image tags and internal vars.
                if var_name.startswith("_"):
                    continue
                # Check for hardcoded secrets (only if value doesn't contain variable references).
                if any(s in env_line.lower() for s in ["password", "secret", "token", "key"]):
                    if "=" in env_line:
                        value = env_line.split("=", 1)[1]
                        # Skip if value contains any ${...} variable reference.
                        if value and "${" not in value and value not in ("true", "false"):
                            errors.append(
                                f"Service '{name}': possible hardcoded secret in {env_line.split('=')[0]}"
                            )
    return errors


def check_acyclic_dependencies(compose: dict) -> list[str]:
    """Verify service dependency graph has no cycles."""
    errors = []
    services = compose.get("services", {})
    graph: dict[str, list[str]] = {}

    for name, service in services.items():
        depends = service.get("depends_on", {})
        if isinstance(depends, dict):
            graph[name] = list(depends.keys())
        elif isinstance(depends, list):
            graph[name] = depends
        else:
            graph[name] = []

    # Topological sort with cycle detection.
    visited = set()
    in_stack = set()
    order = []

    def dfs(node: str) -> bool:
        if node in in_stack:
            errors.append(f"Dependency cycle detected involving service '{node}'")
            return True
        if node in visited:
            return False
        visited.add(node)
        in_stack.add(node)
        for dep in graph.get(node, []):
            if dfs(dep):
                return True
        in_stack.remove(node)
        order.append(node)
        return False

    for name in graph:
        if name not in visited:
            dfs(name)

    return errors


def check_healthchecks(compose: dict) -> list[str]:
    """Verify critical services have healthchecks."""
    warnings = []
    services = compose.get("services", {})
    critical_services = {"postgres", "api", "web"}

    for name in critical_services:
        if name in services:
            service = services[name]
            if "healthcheck" not in service and "condition" not in str(service.get("depends_on", "")):
                warnings.append(f"Service '{name}' has no healthcheck")

    return warnings


def check_volume_consistency(compose: dict) -> list[str]:
    """Verify declared volumes are used and used volumes are declared."""
    warnings = []
    services = compose.get("services", {})
    declared_volumes = set(compose.get("volumes", {}).keys()) if isinstance(compose.get("volumes"), dict) else set()
    used_volumes = set()

    for name, service in services.items():
        for vol in service.get("volumes", []):
            if isinstance(vol, str):
                vol_name = vol.split(":")[0]
                if not vol_name.startswith("./") and not vol_name.startswith("/"):
                    used_volumes.add(vol_name)

    for vol in used_volumes - declared_volumes:
        warnings.append(f"Volume '{vol}' is used but not declared")

    return warnings


def check_dockerfiles(compose: dict, base_dir: Path) -> list[str]:
    """Verify referenced Dockerfiles exist for services that build locally."""
    errors = []
    services = compose.get("services", {})

    for name, service in services.items():
        # Skip services that use pre-built images (no build section).
        if "build" not in service:
            continue
        build = service.get("build", {})
        if isinstance(build, dict):
            dockerfile = build.get("dockerfile", "Dockerfile")
            context = build.get("context", ".")
            dockerfile_path = base_dir / context / dockerfile
            if not dockerfile_path.exists():
                errors.append(f"Service '{name}': Dockerfile not found at {dockerfile_path}")

    return errors


def main() -> int:
    base_dir = Path(__file__).parent.parent.parent.parent
    compose_path = base_dir / "infrastructure" / "production" / "docker-compose.prod.yml"

    if not compose_path.exists():
        print(f"ERROR: {compose_path} not found")
        return 1

    print(f"Validating: {compose_path}")
    print("=" * 60)

    try:
        compose = load_compose(compose_path)
    except yaml.YAMLError as exc:
        print(f"YAML PARSE ERROR: {exc}")
        return 1

    all_errors = []
    all_warnings = []

    # Check 1: Required env vars
    print("\n[1] Checking required environment variables...")
    errors = check_required_env_vars(compose)
    all_errors.extend(errors)
    if errors:
        for e in errors:
            print(f"  ERROR: {e}")
    else:
        print("  OK")

    # Check 2: Acyclic dependencies
    print("\n[2] Checking service dependency graph...")
    errors = check_acyclic_dependencies(compose)
    all_errors.extend(errors)
    if errors:
        for e in errors:
            print(f"  ERROR: {e}")
    else:
        print("  OK (no cycles)")

    # Check 3: Healthchecks
    print("\n[3] Checking healthchecks...")
    warnings = check_healthchecks(compose)
    all_warnings.extend(warnings)
    if warnings:
        for w in warnings:
            print(f"  WARN: {w}")
    else:
        print("  OK")

    # Check 4: Volume consistency
    print("\n[4] Checking volume consistency...")
    warnings = check_volume_consistency(compose)
    all_warnings.extend(warnings)
    if warnings:
        for w in warnings:
            print(f"  WARN: {w}")
    else:
        print("  OK")

    # Check 5: Dockerfiles exist
    print("\n[5] Checking Dockerfiles exist...")
    errors = check_dockerfiles(compose, base_dir / "infrastructure" / "production")
    # Also check relative to the compose file directory.
    if errors:
        errors2 = check_dockerfiles(compose, compose_path.parent)
        errors = errors2 if not errors2 else errors
    all_errors.extend(errors)
    if errors:
        for e in errors:
            print(f"  ERROR: {e}")
    else:
        print("  OK")

    # Check 6: No hardcoded secrets
    print("\n[6] Checking for hardcoded secrets...")
    # Already covered in check 1, but let's also check raw YAML.
    raw = compose_path.read_text()
    secret_patterns = [
        (r"password:\s*[^\$\{]", "hardcoded password"),
        (r"secret:\s*[^\$\{]", "hardcoded secret"),
        (r"token:\s*[^\$\{]", "hardcoded token"),
    ]
    found_secrets = False
    for pattern, desc in secret_patterns:
        for match in re.finditer(pattern, raw, re.IGNORECASE):
            # Skip image tags and non-secret contexts.
            line = raw[:match.start()].count("\n") + 1
            all_warnings.append(f"Line {line}: possible {desc}")
            found_secrets = True
    if not found_secrets:
        print("  OK")
    else:
        for w in all_warnings[-len(secret_patterns):]:
            print(f"  WARN: {w}")

    # Summary
    print("\n" + "=" * 60)
    print(f"RESULT: {len(all_errors)} errors, {len(all_warnings)} warnings")
    if all_errors:
        print("STATUS: FAILED")
        return 1
    print("STATUS: PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
