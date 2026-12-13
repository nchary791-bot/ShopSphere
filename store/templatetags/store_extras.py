from decimal import Decimal

from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def querystring_replace(context, **kwargs):
    """Return URL-encoded query string preserving active filters while updating keys."""
    request = context.get('request')
    if request is None:
        return ''
    params = request.GET.copy()
    for key, value in kwargs.items():
        if value is None or value == '':
            params.pop(key, None)
        else:
            params[key] = str(value)
    return params.urlencode()


@register.filter
def star_states(rating):
    """Return 5 star states ('full', 'half', 'empty') for a numeric rating 0..5."""
    try:
        value = float(rating if rating is not None else Decimal('0'))
    except (TypeError, ValueError):
        value = 0.0

    states = []
    for position in range(1, 6):
        if value >= position - 0.25:
            states.append('full')
        elif value >= position - 0.75:
            states.append('half')
        else:
            states.append('empty')
    return states
