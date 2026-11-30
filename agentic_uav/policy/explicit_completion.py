"""Opt-in D toolset: observed traversal followed by explicit task reporting.

The model cannot assert physical completion. Only an observed final waypoint in
an owned epoch can create a report candidate. Motion assurance is unchanged.
"""
import copy
from agentic_uav.coordination.contract_net import TaskStatus
from agentic_uav.coordination.flight_executor import within_waypoint
from .structured import PolicyError, decision_example


def agent_class(base):
    class ExplicitCompletionAgent(base):
        def __init__(self,*args,**kwargs):
            super().__init__(*args,**kwargs)
            self.completion_evidence={};self.completion_reports=set()

        def _pending_completion(self,now):
            for key,proof in self.completion_evidence.items():
                task=self.tasks[key[0]]
                if (key not in self.completion_reports and task.version==key[1] and
                        task.status==TaskStatus.ASSIGNED and task.assigned_agent==self.agent_id and
                        task.lease_expires_at is not None and now<task.lease_expires_at):
                    return task,proof
            return None,None

        def report_execution(self,task_id,version,now,progress,complete=False,completed_waypoints=None):
            if not complete:
                return super().report_execution(task_id,version,now,progress,completed_waypoints=completed_waypoints)
            route=self.routes[task_id]
            if (self.executor.key!=(task_id,version) or self.executor.index!=len(route) or
                    completed_waypoints!=len(route) or not self.executor.arrivals or
                    self.executor.arrivals[-1]['task_id']!=task_id or self.executor.arrivals[-1]['version']!=version or
                    self.executor.arrivals[-1]['index']!=len(route)-1 or
                    not 0<=now-self.state_time<=self.guardian.config.max_state_age_s or
                    not within_waypoint(self.position,route[-1],self.executor.tolerance,self.executor.z_tolerance)):
                raise PolicyError('completion_requires_observed_route')
            # Retain verified checkpoint and the normal progress lease. Completion
            # reporting does not renew it merely because a model is waiting.
            # Until TASK_COMPLETE, peers receive a conservative nonterminal
            # checkpoint. A replacement can re-observe the final visit.
            previous=max(0,len(route)-1)
            ok=super().report_execution(task_id,version,now,previous/len(route),completed_waypoints=previous)
            if ok:
                # Keep the resumable checkpoint nonterminal until the explicit
                # report commits completion. The full proof is stored separately.
                margin=min(self.lease_s/2,max(1.,2*getattr(self,'settings',{}).get('dt',.1)))
                deadline=min(now+self.inference_timeout,self.tasks[task_id].lease_expires_at-margin)
                self.completion_evidence[(task_id,version)]=dict(observed_at=now,
                    completed_waypoints=len(route),route=copy.deepcopy(route),
                    report_deadline_s=deadline)
                self.record('completion_report_ready',now,task_id=task_id,version=version,
                    evidence_source='observed_waypoint_arrivals',report_deadline_s=deadline,report_budget_s=deadline-now)
            return ok

        def executable_task(self,now):
            task=super().executable_task(now)
            if task is not None and (task.task_id,task.version) in self.completion_evidence:
                return None  # Never re-fly a verified sweep while awaiting its report.
            if task is not None and self.checkpoints.get(task.task_id,0)>=len(self.routes[task.task_id]):
                # An old epoch cannot authorize a new completion claim. Recheck
                # the final visit instead of crashing or replaying the full sweep.
                self.checkpoints[task.task_id]=len(self.routes[task.task_id])-1
            return task

        def _opportunity(self,now):
            task,_=self._pending_completion(now)
            return ('REPORT_VERIFIED_COMPLETION',task.task_id,task.version) if task else super()._opportunity(now)

        def needs_decision(self,now):
            return self._pending_completion(now)[0] is not None or super().needs_decision(now)

        def _tool_candidates(self,now):
            task,_=self._pending_completion(now)
            if task is not None:
                # This task's sweep is finished, but still occupies capacity.
                # Costing other sectors or releasing it creates avoidable churn.
                return dict(report_task_complete=[dict(task_id=task.task_id,task_version=task.version)],
                    hold=[dict(duration_s=min(1.,self.max_hold_seconds))],
                    request_help=[dict(reason_code='COMPLETION_REPORT_BLOCKED')])
            return super()._tool_candidates(now)

        def _example(self,now,candidates):
            if 'report_task_complete' in candidates:
                return decision_example('report_task_complete',copy.deepcopy(candidates['report_task_complete'][0]))
            return super()._example(now,candidates)

        def context(self,now):
            context=super().context(now);task,proof=self._pending_completion(now)
            context['completion_reporting']=dict(mode='explicit_verified',
                pending=dict(task_id=task.task_id,task_version=task.version,
                    completed_waypoints=proof['completed_waypoints'],observed_at=proof['observed_at'],
                    report_deadline_s=proof['report_deadline_s']) if task else None,
                instruction='The sweep is already verified complete. Call report_task_complete now to free task capacity. This sends a protocol report, not a flight command. Do not cost other tasks, wait for bids, restart the sweep, or use report_target. Then bid on eligible open tasks. A bounded deterministic fallback will report if the reporting deadline is missed.')
            return context

        def apply(self,decision,now,gate):
            if decision['selected_tool']!='report_task_complete':
                if decision['selected_tool'] in ('start_search','go_to_waypoint'):
                    p=decision['parameters']
                    if (p['task_id'],p['task_version']) in self.completion_evidence:
                        raise PolicyError('sweep_complete_report_required')
                    if decision['selected_tool']=='start_search' and self.authorized==(p['task_id'],p['task_version']):
                        self._task(p,now,owned=True)
                        return dict(status='search_already_authorized',task_id=p['task_id'],version=p['task_version'])
                return super().apply(decision,now,gate)
            p=decision['parameters'];key=(p['task_id'],p['task_version'])
            task=self.tasks.get(key[0]);proof=self.completion_evidence.get(key)
            if task is None or task.version!=key[1]:raise PolicyError('stale_task_version')
            if proof is None or proof['route']!=self.routes[key[0]]:raise PolicyError('completion_requires_observed_route')
            if key in self.completion_reports:
                return dict(status='completion_already_reported',task_id=key[0],version=key[1])
            self._task(p,now,owned=True)
            # The route proof was captured from the executor, never from model parameters.
            if self.checkpoints.get(key[0],0)!=proof['completed_waypoints']-1:
                raise PolicyError('completion_checkpoint_mismatch')
            if not super().report_execution(*key,now,1.,complete=True,completed_waypoints=proof['completed_waypoints']):
                raise PolicyError('completion_epoch_not_owned')
            self.completion_reports.add(key)
            self.record('completion_report_applied',now,task_id=key[0],version=key[1],source=self.policy_source)
            return dict(status='completion_reported',task_id=key[0],version=key[1])

        def execution_tick(self,now,gate):
            task,proof=self._pending_completion(now)
            if task is not None:
                self._stop_motion(gate)
                if now>=proof['report_deadline_s']:
                    self.record('completion_report_deadline_reached',now,task_id=task.task_id,
                        version=task.version,waiting_s=now-proof['observed_at'],
                        deadline_s=proof['report_deadline_s'])
                    self._fallback(now,gate,'completion_report_deadline')
                return
            return super().execution_tick(now,gate)

        def _fallback(self,now,gate,reason):
            task,_=self._pending_completion(now)
            if task is not None:
                saved=self.policy_source;self.policy_source='deterministic_fallback'
                try:self.apply(decision_example('report_task_complete',dict(task_id=task.task_id,task_version=task.version)),now,gate)
                finally:self.policy_source=saved
            return super()._fallback(now,gate,reason)
    return ExplicitCompletionAgent
