import json
import pytest

CONTRACT = 'contracts/service_cycle.py'
SDK = 'v0.2.16'
TASK = 'Replace the vacuum filter with a new filter.'
CLEANED = 'I inspected and cleaned the existing filter, but did not replace it.'
REPLACED = 'I removed the old filter and installed a new filter in the vacuum.'
UNCLEAR = 'I checked the vacuum filter and the work is not yet confirmed.'
PROMPT = r'.*Assess a maintenance report against the stated service task.*'


def setup(direct_deploy, last=0, current=120, interval=100):
    c = direct_deploy(CONTRACT, sdk_version=SDK)
    assert c.create_cycle('vacuum', 'Workshop Vacuum', TASK, interval, last, current) == '0'
    return c


def row(c, cycle_id='0'):
    return json.loads(c.get_cycle(cycle_id))


def mock(vm, result, quote):
    vm.clear_mocks()
    vm.mock_llm(PROMPT, json.dumps({'result': result, 'report_quote': quote}))


def test_cleaned_then_replaced_full_cycle(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    r = row(c)
    assert r['due'] and r['next_due_meter'] == 100
    assert c.get_count() == 1
    assert c.get_cycle_by_key(r['owner'], 'vacuum') == '0'
    assert c.submit_report('0', CLEANED) == 1
    mock(direct_vm, 'NOT_COMPLETED', 'cleaned the existing filter')
    assert c.assess_report('0') == 'NOT_COMPLETED'
    assert direct_vm.run_validator() is True
    r = row(c)
    assert r['last_service_meter'] == 0 and r['next_due_meter'] == 100 and r['due']
    assert c.submit_report('0', REPLACED) == 2
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    assert c.assess_report('0') == 'COMPLETED'
    assert direct_vm.run_validator() is True
    r = row(c)
    assert r['last_service_meter'] == 120 and r['next_due_meter'] == 220 and not r['due']
    assert [x['status'] for x in r['reports']] == ['NOT_COMPLETED', 'COMPLETED']
    assert r['pending_report'] == 0
    with direct_vm.expect_revert('No report pending'):
        c.assess_report('0')
    with direct_vm.expect_revert('exceed last service'):
        c.submit_report('0', REPLACED)
    assert c.update_meter('0', 220) == 220
    assert row(c)['due'] is True


def test_unclear_and_cancel_do_not_advance(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    c.submit_report('0', UNCLEAR)
    mock(direct_vm, 'UNCLEAR', 'not yet confirmed')
    assert c.assess_report('0') == 'UNCLEAR'
    c.submit_report('0', CLEANED)
    assert c.cancel_report('0') == 'CANCELLED'
    r = row(c)
    assert r['pending_report'] == 0 and r['next_due_meter'] == 100
    assert [x['status'] for x in r['reports']] == ['UNCLEAR', 'CANCELLED']
    with direct_vm.expect_revert('already used'):
        c.submit_report('0', CLEANED)
    with direct_vm.expect_revert('No report pending'):
        c.cancel_report('0')


def test_validator_replays_substance_and_checks_leader(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    c.submit_report('0', REPLACED)
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    c.assess_report('0')
    assert direct_vm.run_validator() is True
    mock(direct_vm, 'COMPLETED', 'removed the old filter')
    assert direct_vm.run_validator() is True
    mock(direct_vm, 'UNCLEAR', 'installed a new filter')
    assert direct_vm.run_validator() is False
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    assert direct_vm.run_validator(leader_result=json.dumps({'result': 'COMPLETED', 'report_quote': 'made up quote'})) is False
    assert direct_vm.run_validator(leader_result='not json') is False
    assert direct_vm.run_validator(leader_error=Exception('error')) is False


@pytest.mark.parametrize('answer', [
    [], {}, {'result': 'COMPLETED'},
    {'result': 'COMPLETED', 'report_quote': 'installed a new filter', 'extra': 'x'},
    {'result': 'UNKNOWN', 'report_quote': 'installed a new filter'},
    {'result': 'COMPLETED', 'report_quote': 'fabricated quote'},
    {'result': 'COMPLETED', 'report_quote': 'short'},
    {'result': 'COMPLETED', 'report_quote': 3},
])
def test_invalid_model_output_leaves_pending(direct_vm, direct_deploy, answer):
    c = setup(direct_deploy)
    c.submit_report('0', REPLACED)
    direct_vm.mock_llm(PROMPT, json.dumps(answer))
    with direct_vm.expect_revert('Invalid or ungrounded'):
        c.assess_report('0')
    r = row(c)
    assert r['pending_report'] == 1
    assert r['reports'][0]['status'] == 'PENDING'
    assert r['reports'][0]['assessment'] == {}
    assert r['next_due_meter'] == 100 and r['last_service_meter'] == 0


def test_meter_freeze_and_monotonicity(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    for meter in (-1, 119, 120, 1000000001):
        with direct_vm.expect_revert('Meter must increase'):
            c.update_meter('0', meter)
    c.submit_report('0', REPLACED)
    with direct_vm.expect_revert('pending'):
        c.update_meter('0', 121)
    with direct_vm.expect_revert('pending'):
        c.submit_report('0', CLEANED)
    assert row(c)['current_meter'] == 120
    c.cancel_report('0')
    assert c.update_meter('0', 121) == 121


def test_permissions_and_independent_owner_keys(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    from genlayer import Address
    with direct_vm.prank(Address('0x' + 'b' * 40)):
        for fn, args in [(c.update_meter, ('0', 121)), (c.submit_report, ('0', REPLACED)),
                         (c.assess_report, ('0',)), (c.cancel_report, ('0',))]:
            with direct_vm.expect_revert('Only the owner'):
                fn(*args)
        assert c.create_cycle('vacuum', 'Other Vacuum', TASK, 100, 0, 120) == '1'
    assert row(c, '0')['owner'] != row(c, '1')['owner']
    assert row(c, '0')['reports'] == []


def test_duplicate_cycle_key_and_missing_records(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    with direct_vm.expect_revert('key already used'):
        c.create_cycle('vacuum', 'Workshop Vacuum', TASK, 1, 0, 1)
    with direct_vm.expect_revert('Unknown cycle'):
        c.get_cycle('99')
    with direct_vm.expect_revert('Unknown cycle key'):
        c.get_cycle_by_key(row(c)['owner'], 'missing')
    assert c.get_count() == 1


@pytest.mark.parametrize('interval', [0, -1, 1000001])
def test_invalid_interval(direct_vm, direct_deploy, interval):
    c = setup(direct_deploy)
    with direct_vm.expect_revert('Invalid interval'):
        c.create_cycle('other', 'Workshop Vacuum', TASK, interval, 0, 120)


@pytest.mark.parametrize(('last', 'current'), [(-1, 0), (2, 1), (0, 1000000001)])
def test_invalid_starting_meter(direct_vm, direct_deploy, last, current):
    c = setup(direct_deploy)
    with direct_vm.expect_revert('Invalid starting meter'):
        c.create_cycle('other', 'Workshop Vacuum', TASK, 100, last, current)


@pytest.mark.parametrize(('key', 'equipment', 'task'), [
    ('', 'Workshop Vacuum', TASK), ('x' * 65, 'Workshop Vacuum', TASK),
    ('other', 'a', TASK), ('other', 'x' * 101, TASK),
    ('other', 'Workshop Vacuum', 'short'), ('other', 'Workshop Vacuum', 'x' * 401),
])
def test_invalid_create_text(direct_vm, direct_deploy, key, equipment, task):
    c = setup(direct_deploy)
    with direct_vm.expect_revert('Invalid text length'):
        c.create_cycle(key, equipment, task, 100, 0, 1)
    assert c.get_count() == 1


@pytest.mark.parametrize('report', ['', 'too short', 'x' * 1201])
def test_invalid_report_length(direct_vm, direct_deploy, report):
    c = setup(direct_deploy)
    with direct_vm.expect_revert('Invalid text length'):
        c.submit_report('0', report)
    assert row(c)['reports'] == []


def test_early_service_allowed_and_history_preserved(direct_vm, direct_deploy):
    c = setup(direct_deploy, last=10, current=40, interval=100)
    assert row(c)['next_due_meter'] == 110 and not row(c)['due']
    c.submit_report('0', REPLACED)
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    c.assess_report('0')
    assert row(c)['next_due_meter'] == 140
    c.update_meter('0', 140)
    c.submit_report('0', REPLACED)
    c.assess_report('0')
    r = row(c)
    assert r['next_due_meter'] == 240
    assert [x['meter'] for x in r['reports']] == [40, 140]


def test_due_boundary_and_maximum_meter(direct_vm, direct_deploy):
    c = setup(direct_deploy, last=999999900, current=999999999, interval=100)
    assert not row(c)['due']
    c.update_meter('0', 1000000000)
    assert row(c)['due']
    c.submit_report('0', REPLACED)
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    c.assess_report('0')
    assert row(c)['next_due_meter'] == 1000000100
    with direct_vm.expect_revert('Meter must increase'):
        c.update_meter('0', 1000000001)


def test_capacity_and_exact_duplicate_same_meter(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    c.submit_report('0', CLEANED)
    c.cancel_report('0')
    with direct_vm.expect_revert('already used'):
        c.submit_report('0', '  ' + CLEANED + '  ')
    for i in range(29):
        c.submit_report('0', f'Inspection report number {i} has no confirmed filter replacement.')
        c.cancel_report('0')
    with direct_vm.expect_revert('capacity'):
        c.submit_report('0', REPLACED)
    assert len(row(c)['reports']) == 30
    assert row(c)['next_due_meter'] == 100


def test_two_cycles_are_isolated(direct_vm, direct_deploy):
    c = setup(direct_deploy)
    assert c.create_cycle('other', 'Workshop Drill', 'Replace the drill air filter with a new filter.', 50, 10, 40) == '1'
    c.submit_report('0', REPLACED)
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    c.assess_report('0')
    assert row(c, '0')['next_due_meter'] == 220
    r = row(c, '1')
    assert r['next_due_meter'] == 60 and r['current_meter'] == 40 and r['reports'] == []


def test_meter_must_increase_after_completed_service(direct_vm, direct_deploy):
    c = setup(direct_deploy, last=5, current=5)
    with direct_vm.expect_revert('exceed last service'):
        c.submit_report('0', REPLACED)
    c.update_meter('0', 6)
    c.submit_report('0', REPLACED)
    mock(direct_vm, 'COMPLETED', 'installed a new filter')
    c.assess_report('0')
    with direct_vm.expect_revert('exceed last service'):
        c.submit_report('0', 'A different report claiming another completed replacement.')
    assert row(c)['next_due_meter'] == 106
