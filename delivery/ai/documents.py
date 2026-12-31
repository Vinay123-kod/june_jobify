"""Phase 1: Prepare Jobify database records into clean RAG documents and metadata."""


def build_job_document(job):
    """Build a structured plain-text document from actual JobNotification fields."""
    deadline = job.application_deadline.isoformat() if job.application_deadline else 'Ongoing / Not specified'
    posted_date = job.posted_date.strftime('%Y-%m-%d') if job.posted_date else 'Unknown'
    description = (job.job_description or '').strip() or 'No detailed description provided.'

    lines = [
        f'Job ID: {job.id}',
        f'Job Title: {job.job_title}',
        f'Company: {job.company_name}',
        f'Job Role: {job.job_role}',
        f'Required Skills: {job.required_skills}',
        f'Experience Required: {job.experience_required}',
        f'Location: {job.job_location}',
        f'Employment Type: {job.employment_type}',
        f'Salary Package: {job.salary_package}',
        f'Number of Openings: {job.number_of_openings}',
        f'Application Deadline: {deadline}',
        f'Job Status: {job.job_status}',
        f'Source: {job.source}',
        f'Posted Date: {posted_date}',
        f'Description: {description}',
    ]
    return '\n'.join(lines)


def build_job_header(job):
    """Short contextual header prepended to each chunk so chunks stay self-contained."""
    return (
        f'Job ID: {job.id} | Title: {job.job_title} | Company: {job.company_name} | '
        f'Role: {job.job_role} | Location: {job.job_location} | '
        f'Skills: {job.required_skills} | Type: {job.employment_type} | '
        f'Experience: {job.experience_required} | Salary: {job.salary_package} | '
        f'Status: {job.job_status}'
    )


def build_job_metadata(job):
    """Return ChromaDB-compatible metadata dict using only primitive types."""
    return {
        'job_id': int(job.id),
        'job_title': str(job.job_title or '')[:200],
        'company_name': str(job.company_name or '')[:200],
        'job_role': str(job.job_role or '')[:150],
        'job_location': str(job.job_location or '')[:150],
        'employment_type': str(job.employment_type or '')[:50],
        'job_status': str(job.job_status or '')[:20],
        'source': str(job.source or 'local')[:50],
        'source_type': 'job_notification',
    }
