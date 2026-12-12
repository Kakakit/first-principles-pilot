"""Parameter advice is separate from file identity and dispatch receipts."""
REVIEW = 'advisory-v1'


def advisory(record):
    return record.get('parameter_review') == REVIEW


def advise(warnings, check, *args, **kwargs):
    try:
        return check(*args, **kwargs)
    except (ValueError, TypeError, ZeroDivisionError) as exc:
        warnings.append(str(exc))


def input_audit(audit, manifest):
    if not advisory(manifest):
        return audit
    # File existence, structure/order and readable transfer remain execution facts.
    errors, suggestions = [], []
    for message in audit.get('errors', []):
        physical_file = (str(message).startswith(('POSCAR ', 'POTCAR ', 'KPOINTS ', 'missing '))
                         or any(str(message).endswith(tail) for tail in
                                ('is not a regular file', 'is empty', 'cannot be read',
                                 'required by INCAR restart settings', 'is not UTF-8 text')))
        (errors if physical_file else suggestions).append(message)
    return {**audit, 'errors': errors,
            'warnings': list(audit.get('warnings', [])) + suggestions,
            'parameter_review': REVIEW, 'status': 'FAIL' if errors else 'PASS'}
