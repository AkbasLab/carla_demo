"""D completion-tool semantics, independently of any model's preferred answer."""
import json
import tempfile
import unittest
from pathlib import Path
import test_phase12_agents as fixtures
from agentic_uav.policy.explicit_completion import agent_class
from agentic_uav.policy.persistent import PersistentAgent
from agentic_uav.policy.structured import ReplayProvider,PolicyError,decision_example,validate_decision,decision_schema
from agentic_uav.coordination.contract_net import TaskStatus
from agentic_uav.experiments.comparison import configuration,run_comparison


class CompletionTests(unittest.TestCase):
    setUpBase=fixtures.AgentTests.setUp

    def setUp(self):
        self.setUpBase();old=self.a;v=self.m['vehicles'][old.agent_id]
        self.a=agent_class(PersistentAgent)(old.agent_id,old.peers,self.bus.endpoint(old.agent_id),self.tasks,v['start_position'],
            role=v['role'],routes=self.routes,home=v['home'],relay_point=self.m['relay_point'],guardian=self.guardian,
            output_dir=self.tmp.name,provider=ReplayProvider(),mission=self.m['mission'],lease_s=45,bid_window=2)
        self.a.peer_beliefs=old.peer_beliefs
        self.task=self.a.tasks['SEARCH_SECTOR_A'];self.task.status=TaskStatus.ASSIGNED
        self.task.assigned_agent=self.a.agent_id;self.task.version=1;self.task.lease_expires_at=1000
        self.a.claim_time[self.task.task_id]=0;self.a.acks[self.task.task_id]=set(self.a.peers)
        self.now=3;self.fresh()

    def fresh(self):
        self.a.state_time=self.now;self.clock[0]=self.now
        for p,b in self.a.peer_beliefs.items():b['observed_at']=self.now;self.a.last_heartbeat[p]=self.now

    def traverse(self):
        self.a.executor.update(self.a,self.now)
        for target in self.a.routes[self.task.task_id]:
            self.now+=1;self.fresh();self.a.position=list(target)
            self.a.executor.update(self.a,self.now)

    def report(self):
        return self.a.apply(decision_example('report_task_complete',dict(task_id=self.task.task_id,task_version=1)),self.now,self.gate)

    def test_cannot_report_unobserved_work(self):
        with self.assertRaisesRegex(PolicyError,'completion_requires_observed_route'):self.report()
        self.assertNotIn('report_task_complete',self.a.context(self.now)['available_tools'])
        self.assertEqual(self.task.status,TaskStatus.ASSIGNED)

    def test_verified_sweep_requires_report_and_does_not_restart(self):
        self.traverse();self.assertEqual(self.task.status,TaskStatus.ASSIGNED)
        context=self.a.context(self.now)
        self.assertEqual(context['decision_format']['example']['selected_tool'],'report_task_complete')
        self.assertIn('report_task_complete',context['available_tools']);self.assertNotIn('start_search',context['available_tools'])
        validate_decision(json.dumps(context['decision_format']['example']),self.a.peers)
        decision_schema(context)
        with self.assertRaisesRegex(PolicyError,'sweep_complete_report_required'):
            self.a.apply(decision_example('start_search',dict(task_id=self.task.task_id,task_version=1)),self.now,self.gate)
        self.a.execution_tick(self.now,self.gate);self.assertFalse(self.executed)
        self.report();self.report()
        self.assertEqual(self.task.status,TaskStatus.COMPLETE)
        self.assertEqual(sum(x['event']=='work_completed' for x in self.a.events),1)
        self.assertNotIn('report_task_complete',self.a.context(self.now)['available_tools'])

    def test_expired_or_changed_epoch_cannot_report(self):
        self.traverse();self.task.version=2
        with self.assertRaisesRegex(PolicyError,'stale_task_version'):self.report()
        self.task.version=1;self.task.lease_expires_at=self.now
        with self.assertRaisesRegex(PolicyError,'task_not_owned'):self.report()

    def test_completion_cannot_be_injected_by_direct_progress_call(self):
        with self.assertRaisesRegex(PolicyError,'completion_requires_observed_route'):
            self.a.report_execution(self.task.task_id,1,self.now,1.,complete=True,completed_waypoints=len(self.a.routes[self.task.task_id]))

    def test_reassigned_epoch_reobserves_final_visit_without_replaying_sweep(self):
        self.traverse();self.task.version=2
        self.a.executor.update(self.a,self.now)
        result=self.a.apply(decision_example('report_task_complete',dict(task_id=self.task.task_id,task_version=2)),self.now,self.gate)
        self.assertEqual(result['status'],'completion_reported')
        self.assertEqual(sum(x['version']==2 for x in self.a.executor.arrivals),1)

    def test_expired_unreported_sweep_can_be_costed_before_execution(self):
        self.traverse()
        self.task.lease_expires_at=self.now
        self.a.announce(self.task,self.now,2)
        # Protocol/bid calculation runs before executable_task() in a tick.
        result=self.a._cost(self.task,self.now)
        self.assertIn('route_feasible',result)
        self.assertEqual(self.a.checkpoints[self.task.task_id],len(self.a.routes[self.task.task_id])-1)
        self.assertNotIn('report_task_complete',self.a.context(self.now)['available_tools'])

    def test_v2_protocol_can_rebid_after_completion_report_lease_expires(self):
        from agentic_uav.experiments.architectures import ComparisonAgent
        from agentic_uav.experiments.pilot_resilience_v2 import agent_class as v2_class
        from agentic_uav.comm.degraded import ObservedEndpoint
        c=configuration(dict(architecture='D',resilience=dict(enabled=True),pilot_resilience_v2=dict(enabled=True)))
        settings={**c,**c['ablations'],'horizon_s':1000}
        old=self.a;v=self.m['vehicles'][old.agent_id]
        self.a=agent_class(v2_class(ComparisonAgent))(old.agent_id,old.peers,
            ObservedEndpoint(self.bus.endpoint(old.agent_id),old.agent_id,lambda:self.clock[0]),
            self.tasks,v['start_position'],role=v['role'],routes=self.routes,home=v['home'],
            relay_point=self.m['relay_point'],guardian=self.guardian,output_dir=self.tmp.name,
            provider=ReplayProvider(),mission=self.m['mission'],lease_s=45,bid_window=2,
            architecture='D',settings=settings,initial_roles={k:v['role'] for k,v in self.m['vehicles'].items()})
        self.a.peer_beliefs=old.peer_beliefs
        self.task=self.a.tasks['SEARCH_SECTOR_A'];self.task.status=TaskStatus.ASSIGNED
        self.task.assigned_agent=self.a.agent_id;self.task.version=1;self.task.lease_expires_at=1000
        self.a.claim_time[self.task.task_id]=0;self.a.acks[self.task.task_id]=set(self.a.peers)
        self.traverse();self.task.lease_expires_at=self.now
        self.a.announce(self.task,self.now,2)
        self.a._deadline_bids(self.now)
        self.a.context(self.now)
        self.assertEqual(self.a.checkpoints[self.task.task_id],len(self.a.routes[self.task.task_id])-1)
        self.assertEqual(self.task.status,TaskStatus.BIDDING)
        self.assertFalse(self.a.completion_reports)

    def test_pending_report_does_not_offer_cost_for_finished_sweep(self):
        self.traverse();c=self.a.context(self.now)
        costs=c['tool_candidates'].get('compute_task_cost',[])
        self.assertNotIn(self.task.task_id,[p['task_id'] for p in costs])

    def test_completion_phase_only_offers_reporting_and_bounded_deferral(self):
        self.traverse();c=self.a.context(self.now)
        self.assertEqual(set(c['available_tools']),{'report_task_complete','hold','request_help'})
        schema=decision_schema(c)
        self.assertEqual(schema['oneOf'][0]['properties']['selected_tool']['const'],'report_task_complete')
        self.assertEqual(schema['properties']['selected_tool']['enum'][0],'report_task_complete')

    def test_report_deadline_falls_back_once_without_model_credit_or_lease_extension(self):
        self.traverse();original_lease=self.task.lease_expires_at
        proof=self.a.completion_evidence[(self.task.task_id,1)]
        self.assertLess(proof['report_deadline_s'],original_lease)
        self.now=proof['report_deadline_s']-.01;self.fresh()
        self.a.execution_tick(self.now,self.gate)
        self.assertEqual(self.task.status,TaskStatus.ASSIGNED)
        self.assertEqual(self.task.lease_expires_at,original_lease)
        self.now=proof['report_deadline_s'];self.fresh()
        self.a.execution_tick(self.now,self.gate);self.a.execution_tick(self.now,self.gate)
        self.assertEqual(self.task.status,TaskStatus.COMPLETE)
        self.assertEqual(self.a.fallback_count,1);self.assertEqual(self.a.model_decisions,0)
        self.assertEqual(sum(e['event']=='work_completed' for e in self.a.events),1)
        report=next(e for e in self.a.events_policy if e['event']=='completion_report_applied')
        self.assertEqual(report['source'],'deterministic_fallback')

    def test_reporting_deadline_precedes_lease_when_inference_budget_is_long(self):
        self.a.inference_timeout=1000;self.traverse()
        proof=self.a.completion_evidence[(self.task.task_id,1)]
        self.assertLess(proof['report_deadline_s'],self.task.lease_expires_at)
        self.now=proof['report_deadline_s'];self.fresh();self.a.execution_tick(self.now,self.gate)
        self.assertEqual(self.task.status,TaskStatus.COMPLETE)

    def test_response_arriving_after_reporting_fallback_cannot_double_complete(self):
        self.traverse();self.a.request(self.now)
        self.assertIsNotNone(self.a.pending)
        proof=self.a.completion_evidence[(self.task.task_id,1)]
        self.now=proof['report_deadline_s'];self.fresh()
        self.a.execution_tick(self.now,self.gate);self.a.poll(self.now,self.gate)
        self.assertEqual(sum(e['event']=='work_completed' for e in self.a.events),1)
        self.assertEqual(self.a.model_decisions,0)
        self.assertTrue(any(e['event']=='decision_superseded' for e in self.a.events_policy))

    def test_expired_report_is_not_committed_by_deadline_fallback(self):
        self.traverse();self.now=self.task.lease_expires_at;self.fresh()
        self.a.execution_tick(self.now,self.gate)
        self.assertFalse(self.a.completion_reports)
        self.assertNotEqual(self.task.status,TaskStatus.COMPLETE)

    def test_fallback_reporting_is_separately_attributed(self):
        self.traverse();self.a._fallback(self.now,self.gate,'inference_timeout')
        reports=[e for e in self.a.events_policy if e['event']=='completion_report_applied']
        self.assertEqual(reports[0]['source'],'deterministic_fallback');self.assertEqual(self.a.model_decisions,0)
        self.assertEqual(self.a.fallback_count,1)

    def test_repeated_start_preserves_waypoint_index(self):
        d=decision_example('start_search',dict(task_id=self.task.task_id,task_version=1))
        self.a.apply(d,self.now,self.gate);self.a.executor.update(self.a,self.now)
        self.a.position=list(self.a.routes[self.task.task_id][0]);self.a.executor.update(self.a,self.now)
        before=self.a.executor.index
        self.a.apply(d,self.now,self.gate)
        self.assertEqual(self.a.executor.index,before);self.assertEqual(before,1)

    def test_reporting_frees_capacity_for_open_task_bid(self):
        self.traverse();self.report();other=self.a.tasks['SEARCH_SECTOR_B']
        other.status=TaskStatus.BIDDING;other.version=2;self.a.auction_end[other.task_id]=self.now+20
        self.a.bids[other.task_id]={}
        # This test concerns protocol eligibility, not geometry planning.
        self.a._cost=lambda task,now:dict(route_feasible=True,battery_sufficient=True)
        self.assertIn('send_bid',self.a.context(self.now)['available_tools'])


class ConfigurationTests(unittest.TestCase):
    def test_variant_is_opt_in_and_D_only(self):
        self.assertEqual(configuration()['d_toolset'],'baseline')
        self.assertEqual(configuration(dict(architecture='D',d_toolset='explicit_completion'))['d_toolset'],'explicit_completion')
        for arch in 'ABC':
            with self.assertRaises(ValueError):configuration(dict(architecture=arch,d_toolset='explicit_completion'))

    def test_shared_mock_integration_reports_four_tasks_once(self):
        with tempfile.TemporaryDirectory() as out:
            s=run_comparison(dict(architecture='D',d_toolset='explicit_completion',clock_mode='simulated',
                output_dir=out,ticks=3000))
            self.assertTrue(s['mission_complete']);self.assertEqual(s['duplicate_task_completions'],0)
            self.assertEqual(s['d_toolset'],'explicit_completion');self.assertTrue(s['all_dispatched_actions_guarded'])
            self.assertFalse(s['llm_inference'])
            ev=[json.loads(line) for f in Path(out).glob('Drone*/decision_history.jsonl') for line in f.read_text().splitlines()]
            self.assertEqual(sum(x['event']=='completion_report_applied' for x in ev),4)

    def test_two_agents_complete_four_tasks_through_multiple_reports(self):
        with tempfile.TemporaryDirectory() as root:
            mission=json.loads(Path('configs/phase12/mission.example.json').read_text())
            mission['vehicles']={k:v for k,v in mission['vehicles'].items() if k in ('Drone1','Drone2')}
            path=Path(root)/'mission.json';path.write_text(json.dumps(mission))
            s=run_comparison(dict(architecture='D',d_toolset='explicit_completion',clock_mode='simulated',
                mission_config=str(path),initial_assignments=dict(Drone1=['SEARCH_SECTOR_A','SEARCH_SECTOR_B'],
                Drone2=['SEARCH_SECTOR_C','SEARCH_SECTOR_D']),output_dir=str(Path(root)/'run'),ticks=3000))
            self.assertTrue(s['mission_complete']);self.assertEqual(s['duplicate_task_completions'],0)
            self.assertTrue(s['all_dispatched_actions_guarded']);self.assertEqual(len(s['completed_task_ids']),4)

    def test_model_holding_after_each_sweep_cannot_block_reporting_indefinitely(self):
        class Deferring(ReplayProvider):
            def generate(self,prompt):
                c=json.loads(prompt)
                if c.get('completion_reporting',{}).get('pending'):
                    return json.dumps(decision_example('hold',dict(duration_s=1.)))
                return super().generate(prompt)
        with tempfile.TemporaryDirectory() as out:
            s=run_comparison(dict(architecture='D',d_toolset='explicit_completion',clock_mode='simulated',
                output_dir=out,ticks=3000,progress_timeout=100),provider=Deferring())
            self.assertTrue(s['mission_complete']);self.assertEqual(s['duplicate_task_completions'],0)
            self.assertEqual(s['completion_reports_by_source'],{'deterministic_fallback':4})
            self.assertFalse(s['llm_inference']);self.assertTrue(s['all_dispatched_actions_guarded'])
