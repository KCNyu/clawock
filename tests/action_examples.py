"""Label historical examples explicitly at the writer boundary."""
from clawock import prose_claims
from clawock.decision.plans import plan_holds
from clawock.harness.validation import check_plan_consistency


def declared(original, ctx, name):
    # The old free-form line itself must never authorize a protected mention.
    assert check_plan_consistency(original, ctx), original
    held = plan_holds(ctx.get('plan_context'))
    claim = prose_claims.action_catalog(ctx, held)[name]
    renderer = prose_claims.ClaimRenderer(ctx, plan_holds=held)
    text = renderer.render(claim['token'], 'test')
    assert not renderer.issues and text == claim['display']
    assert renderer.action_lines == [text]
    assert check_plan_consistency(text + '\n' + original, ctx, action_lines=renderer.action_lines)
    return check_plan_consistency(text, ctx, action_lines=renderer.action_lines)


def refusal(original, ticker='SPCH'):
    ctx = {'holding_policies': {ticker: {'forbid_reduce_advice': True}}}
    return declared(original, ctx, f'holding_policies.{ticker}.hold')


def conditional(original, direction='price_below'):
    row = dict(ticker='07226', action='cut', condition=direction, condition_price=2.156,
               decision_id='recheck', execution_status='unknown', shares=10)
    ctx = {'plan_context': {'open': [row]}}
    result = declared(original, ctx, 'plan_context.open.0.reduce')
    token = prose_claims.action_catalog(ctx, set())['plan_context.open.0.reduce']['token']
    row['condition_price'] = 2.157
    renderer = prose_claims.ClaimRenderer(ctx)
    renderer.render(token, 'test')
    assert renderer.issues
    return result
