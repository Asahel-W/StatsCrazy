import re




# Regex pattern explanation:
# ^(?P<first>\S+)          -> Matches the first word (First Name)
# (?:[ \t]+(?P<last>.+))?$ -> Optionally matches any remaining text as the Last Name
name_regex = re.compile(r'^(?P<first>\S+)(?:[ \t]+(?P<last>.+))?$')


def parse_name(full_name):
    # Strip any accidental leading/trailing whitespace
    full_name = full_name.strip()

    match = name_regex.match(full_name)
    if match:
        data = match.groupdict()
        # If there is no last name, default it to None (or an empty string "")
        return data['first'], data['last']
    return None, None
