#!/usr/bin/env python3
"""
Coverage report validation script for generate-ut-for-go skill.
Validates mathematical consistency, format correctness, and disclaimer presence.

Usage: python scripts/verify-coverage-report.py <coverage_report_path>

Exit codes:
  0: All validations passed
  1: Critical issues found (mathematical inconsistency, missing disclaimer)
  2: Format issues found (missing labels, wrong format)
"""

import sys
import re
import os

def verify_coverage_report(coverage_report_path):
    """Validate coverage report format and mathematical consistency."""
    
    if not os.path.exists(coverage_report_path):
        print(f"ERROR: Coverage report not found: {coverage_report_path}")
        return 1
    
    with open(coverage_report_path, 'r', encoding='utf-8') as f:
        content = f.read()
        lines = content.split('\n')
    
    errors = []
    warnings = []
    
    # Parse coverage report
    total_lines = None
    covered_lines = None
    coverage_percentage = None
    has_disclaimer = False
    uncovered_label_present = False
    unreachable_count = None  # lines excluded from denominator (Step 3 unreachable-line rule)
    
    for line in lines:
        line_lower = line.lower().strip()
        
        # Extract total lines
        if 'lines total' in line_lower or 'total executable lines' in line_lower:
            match = re.search(r'(\d+)', line)
            if match:
                total_lines = int(match.group(1))
        
        # Extract covered lines
        if 'lines covered' in line_lower or 'covered lines' in line_lower:
            match = re.search(r'(\d+)', line)
            if match:
                covered_lines = int(match.group(1))
        
        # Extract coverage percentage
        if 'coverage percentage' in line_lower or 'after' in line_lower:
            # Check for disclaimer
            if 'estimated' in line_lower:
                has_disclaimer = True
            
            # Extract percentage value
            match = re.search(r'(\d+\.?\d*)%', line)
            if match:
                coverage_percentage = float(match.group(1))
        
        # Check for uncovered line numbers label
        if 'uncovered' in line_lower:
            uncovered_label_present = True
        
        # Extract unreachable line count (denominator correction, Step 3)
        if 'unreachable' in line_lower and 'excluded from denominator' in line_lower:
            # Count digits in the line — if "None", unreachable_count = 0
            if 'none' in line_lower:
                unreachable_count = 0
            else:
                # Count comma-separated line numbers, or extract an explicit count
                nums = re.findall(r'\d+', line)
                if nums:
                    # Heuristic: if line looks like a list of line numbers, count them;
                    # if it contains an explicit "count=N" use that.
                    count_match = re.search(r'count\s*[:=]\s*(\d+)', line_lower)
                    if count_match:
                        unreachable_count = int(count_match.group(1))
                    else:
                        unreachable_count = len(nums)
    
    # Validation 1: Mathematical consistency — with unreachable denominator correction
    if total_lines and covered_lines and coverage_percentage:
        # Effective denominator = total - unreachable (if unreachable lines declared)
        if unreachable_count is not None and unreachable_count > 0:
            effective_total = total_lines - unreachable_count
            calculated_percentage = (covered_lines / effective_total) * 100 if effective_total > 0 else 0.0
            denom_note = f" [denominator corrected: {total_lines} total - {unreachable_count} unreachable = {effective_total} effective]"
        else:
            calculated_percentage = (covered_lines / total_lines) * 100
            denom_note = ""
        
        # Allow small rounding difference (0.1%)
        if abs(calculated_percentage - coverage_percentage) > 0.1:
            errors.append(f"CRITICAL: Mathematical inconsistency. Coverage percentage {coverage_percentage}% does not match calculated ({covered_lines}/{total_lines}{('- ' + str(unreachable_count) + ' unreachable') if unreachable_count else ''})*100 = {calculated_percentage:.1f}%{denom_note}")
        else:
            print(f"✅ Mathematical consistency verified: ({covered_lines}/{total_lines}{(' - ' + str(unreachable_count) + ' unreachable') if unreachable_count else ''})*100 = {calculated_percentage:.1f}%{denom_note}")
    
    # Validation 1b: Unreachable count sanity (cannot exceed total, cannot be negative)
    if unreachable_count is not None and total_lines is not None:
        if unreachable_count > total_lines:
            errors.append(f"CRITICAL: Unreachable line count ({unreachable_count}) exceeds total lines ({total_lines}). Denominator correction is invalid.")
        if unreachable_count > 0 and covered_lines is not None:
            # covered lines cannot exceed effective total
            effective_total = total_lines - unreachable_count
            if covered_lines > effective_total:
                errors.append(f"CRITICAL: Covered lines ({covered_lines}) exceed effective total ({effective_total} = {total_lines}-{unreachable_count}). Denominator correction is invalid.")
    
    # Validation 1c: Unreachable lines require a reason (abuse guard)
    if unreachable_count is not None and unreachable_count > 0:
        has_reason = bool(re.search(r'\bU[1-5]\b|pattern\s*U|reason', content, re.IGNORECASE))
        if not has_reason:
            warnings.append("WARNING: Unreachable lines declared but no pattern reason (U1-U5) found. Every unreachable claim must cite a concrete pattern (Step 3 unreachable-line rule) to prevent inflating coverage.")
    
    # Validation 2: Disclaimer for estimated coverage
    # Check if coverage has "(estimated)" or "(verified)" label
    has_estimated_label = re.search(r'\(estimated', content, re.IGNORECASE)
    has_verified_label = re.search(r'\(verified\)', content, re.IGNORECASE)
    
    # If estimated label found, check disclaimer
    if has_estimated_label:
        if 'go toolchain unavailable' in content.lower() or 'go unavailable' in content.lower():
            has_disclaimer = True
            print("✅ Estimated coverage disclaimer verified: (estimated - Go toolchain unavailable)")
        else:
            warnings.append("WARNING: Estimated coverage label found but missing reason disclaimer. Add: (estimated - Go toolchain unavailable)")
    
    # If verified label found, ensure it's NOT for estimated coverage
    if has_verified_label and has_estimated_label:
        errors.append("CRITICAL: Both (verified) and (estimated) labels found. Use (estimated) with disclaimer for estimated coverage, (verified) for actual measurement only.")
    
    # Validation 3: Uncovered line numbers label
    if not uncovered_label_present:
        warnings.append("WARNING: Missing 'Uncovered line numbers:' label. Script requires 'uncovered' substring in line. Use exact label: 'Uncovered line numbers: line numbers or \"All lines covered\"'")
    else:
        print("✅ Uncovered line numbers label present")
    
    # Validation 4: No PENDING values (use word-boundary regex to avoid false positives from identifiers like "XPending")
    pending_values = re.findall(r'\bPENDING\b|\bTBD\b|\b待定\b', content, re.IGNORECASE)
    if pending_values:
        errors.append(f"CRITICAL: PENDING values found ({len(pending_values)}). Coverage report must have numeric percentages with mathematical consistency.")
    
    # Validation 5: Required fields present
    required_fields = ['function:', 'before:', 'after:', 'lines total', 'lines covered', 'coverage percentage']
    
    for field in required_fields:
        if field.lower() not in content.lower():
            warnings.append(f"WARNING: Missing required field '{field}'. Coverage report must include: Function, Before, After, Lines total, Lines covered, Coverage percentage, Uncovered line numbers")
    
    # Validation 6: Coverage >= 90% (warning only)
    if coverage_percentage and coverage_percentage < 90.0:
        warnings.append(f"WARNING: Coverage {coverage_percentage}% below 90% threshold. Add tests for uncovered branches.")
    
    # Print results
    print("=" * 80)
    print("COVERAGE REPORT VALIDATION RESULTS")
    print("=" * 80)
    
    if errors:
        print("\nCRITICAL ERRORS (must fix):")
        for error in errors:
            print(f"  ❌ {error}")
    
    if warnings:
        print("\nWARNINGS (should fix):")
        for warning in warnings:
            print(f"  ⚠️  {warning}")
    
    if not errors and not warnings:
        print("\n✅ OK - Coverage report passes all validation checks")
        print(f"  - Total lines: {total_lines}")
        print(f"  - Covered lines: {covered_lines}")
        print(f"  - Coverage percentage: {coverage_percentage}%")
        print(f"  - Mathematical consistency: verified")
        print(f"  - Uncovered label: present")
        print(f"  - Disclaimer: {has_disclaimer}")
        return 0
    
    print("\n" + "=" * 80)
    print("FIX INSTRUCTIONS:")
    print("=" * 80)
    
    if "Mathematical inconsistency" in str(errors):
        print("- Recalculate coverage percentage:")
        print("  percentage = (covered_lines / total_lines) * 100")
        print("  Example: (37/40)*100 = 92.5%")
        print("  Ensure header matches calculation exactly")
    
    if "disclaimer" in str(warnings):
        print("- Add disclaimer for estimated coverage:")
        print("  Coverage percentage: (M/N)*100 = YY.Y% (estimated - Go toolchain unavailable)")
        print("  NEVER use (verified) label for estimated values")
    
    if "Uncovered line numbers" in str(warnings):
        print("- Add uncovered line numbers section with exact label:")
        print("  Uncovered line numbers: line numbers or \"All lines covered\"")
        print("  Script checks for 'uncovered' substring in line_lower")
    
    if "PENDING values" in str(errors):
        print("- Replace PENDING/TBD with numeric values:")
        print("  Calculate actual percentage with formula")
        print("  Use estimated values with disclaimer if Go unavailable")
    
    if "below 90%" in str(warnings):
        print("- Add tests for uncovered branches:")
        print("  Identify uncovered lines from coverage report")
        print("  Generate tests with mock injection and observable verification")
        print("  Iterate until coverage >= 90%")
    
    if errors:
        return 1
    elif warnings:
        return 2
    else:
        return 0

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python scripts/verify-coverage-report.py <coverage_report_path>")
        sys.exit(1)
    
    coverage_report_path = sys.argv[1]
    exit_code = verify_coverage_report(coverage_report_path)
    sys.exit(exit_code)