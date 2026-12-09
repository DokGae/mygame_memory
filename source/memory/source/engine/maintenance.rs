//! Maintenance observations and bounded, read-only activity evidence.
use crate::memory::{World, fresh};
use serde_json::{Value, json};

fn value(report: &mut Value, id: &str, observation: Value, readable: Option<bool>) {
    if let Some(row) = report["checks"].as_array_mut().and_then(|rows| rows.iter_mut().find(|r|r["id"]==id)) {
        row["value"] = observation;
        row["verification"] = json!("structure_only");
        if let Some(ok) = readable {
            row["status"] = json!(if ok {"pass"} else {"check"});
            row["detail"] = json!(if ok {"현재값 확인 · 상태 전환은 별도 검증 필요"} else {"현재 상태에서 확인할 수 없음 · 동작 검증 필요"});
        }
    }
}

pub fn observations(report: &mut Value, world: &World) {
    let w = json!(world);
    report["observations"] = w.clone();
    for (id, observation) in [
        ("owner", w["owner"].clone()),
        ("effects", w["owner"]["effects"].clone()),
        ("cooldowns", w["cooldowns"].clone()), ("charges",w["charges"].clone()),
        ("slots",json!({"skills":world.slots,"items":world.items})),
        ("items",w["item_ends"].clone()), ("target",json!({"selected_target_id":world.selected_target_id,"actor":world.target})),
        ("hud",w["hud"].clone()),
    ] { value(report,id,observation,None); }
    value(report,"mouse",json!(world.mouse_mode),Some(world.mouse_mode.is_some()));
    let hud = world.hud.as_ref().filter(|h|h.owner_handle==world.owner.handle && fresh(h.observed_at,world.observed_at,1.5));
    value(report,"resurrection",json!(hud.and_then(|h|h.resurrection_window_visible)),Some(hud.and_then(|h|h.resurrection_window_visible).is_some()));
    value(report,"shield",json!(hud.and_then(|h|h.shield)),Some(hud.and_then(|h|h.shield).is_some()));
    value(report,"toggles",json!({"darkstrike":world.darkstrike,"darkstrike_remaining":crate::memory::darkstrike_remaining(world.owner.effects.as_ref(),world.observed_at),"darkstrike_effect_code":183300071,"hud":hud.map(|h|&h.toggles)}),Some(world.darkstrike.is_some()));
    let direction = crate::facing::current(Some(world),world.observed_at);
    value(report,"facing",json!(direction),Some(direction.is_some()));
    value(report,"distance",json!(crate::geometry::world_distance(Some(world),None)),None);
    let charge = crate::inventory::selected_charge(world,13060000);
    let learned: Vec<u32> = hud.and_then(|h|h.levels.as_ref()).into_iter().flat_map(|m|m.iter()).filter(|(c,l)|**c/10000==1306 && **c!=13060000 && **l>0).map(|(c,_)|*c).collect();
    value(report,"ambush",json!({"learned_variants":learned,"selected_charge":charge}),Some(charge.is_some()));
}

pub fn activity(report: &mut Value, world: Option<&World>, now: f64) {
    let Some(w) = world.filter(|w|fresh(w.observed_at,now,1.5) && !w.owner.handle.is_empty()) else {
        report["activity"] = json!({"status":"waiting","detail":"현재 캐릭터의 최신 메모리 수신 대기 · 연결이 끊기면 진행을 초기화합니다.","samples":0});
        return;
    };
    if report["observations"]["owner"]["handle"].is_array() && report["observations"]["owner"]["handle"] != json!(w.owner.handle) {
        report["activity"] = json!({"status":"waiting","detail":"캐릭터가 변경되었습니다. 전체 점검을 다시 실행하세요.","samples":0});
        return;
    }
    let Some(charge) = crate::inventory::selected_charge(w,13060000) else {
        report["activity"] = json!({"status":"waiting","detail":"기습 충전·현재 특성을 확인할 수 없습니다. 살성 캐릭터와 학습 정보를 확인하세요.","samples":0});
        return;
    };
    let variants: Vec<_> = w.hud.as_ref().filter(|h|h.owner_handle==w.owner.handle && fresh(h.observed_at,w.observed_at,1.5)).and_then(|h|h.levels.as_ref()).into_iter().flat_map(|m|m.iter()).filter(|(c,l)|**c/10000==1306 && **c!=13060000 && **l>0).map(|(c,_)|*c).collect();
    if variants.len()!=1 || !w.charges.as_ref().and_then(|m|m.get(&variants[0])).is_some_and(|c|std::ptr::eq(c,charge)) || !charge.remaining_ms.is_finite() || charge.remaining_ms<0. {
        report["activity"] = json!({"status":"waiting","detail":"기습 현재 특성이 모호합니다. 검증을 시작하지 않았습니다.","samples":0});
        return;
    }
    let a = &mut report["activity"];
    let same = a["owner"]==json!(w.owner.handle) && a["variant"]==json!(variants[0]);
    let last_at = a["last_at"].as_f64().unwrap_or(0.);
    if same && w.observed_at<=last_at {return;}
    if !same || w.observed_at-last_at>2. {
        *a=json!({"status":"observing","detail":"기습을 사용하세요. 소모·시간 감소·회복을 기다립니다.","owner":w.owner.handle,"variant":variants[0],"samples":0,"consumed":false,"countdown":false,"recovered":false});
    } else {
        let previous = a["charges"].as_u64().unwrap_or(charge.charges as u64);
        if (charge.charges as u64)<previous { a["consumed"]=json!(true); }
        if a["consumed"]==true && charge.remaining_ms>0. && a["remaining_ms"].as_f64().is_some_and(|v|v>charge.remaining_ms) {a["countdown"]=json!(true);}
        if a["consumed"]==true && charge.charges as u64>previous {a["recovered"]=json!(true);}
    }
    a["last_at"]=json!(w.observed_at);a["charges"]=json!(charge.charges);a["remaining_ms"]=json!(charge.remaining_ms);
    a["samples"]=json!(a["samples"].as_u64().unwrap_or(0)+1);
    if a["consumed"]==true && a["countdown"]==true && a["recovered"]==true {
        a["status"]=json!("observed");a["detail"]=json!("기습 소모·재충전 시간 감소·회복을 메모리에서 관측했습니다. 게임 화면과 수치 일치는 별도 확인하세요.");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn world(at:f64,n:u8,remaining:f64)->World {
        serde_json::from_value(json!({"observed_at":at,"owner":{"handle":[1,2,3,4,5,6,7,8]},"target":null,"cooldowns":{},"item_ends":{},"items":{},"darkstrike":null,"slots":{"4":[13060000,0,0,0]},"charges":{"13060150":{"charges":3,"total_ms":0.,"remaining_ms":0.},"13061450":{"charges":n,"total_ms":12000.,"remaining_ms":remaining}},"hud":{"owner_handle":[1,2,3,4,5,6,7,8],"observed_at":at,"preset":1,"shield":0,"toggles":{},"levels":{"13061450":20}}})).unwrap()
    }
    #[test]
    fn activity_requires_consumption_countdown_and_recovery_and_resets_on_disconnect() {
        let mut r=json!({});
        for (at,n,t) in [(100.,3,0.),(100.2,2,12000.),(100.4,2,11800.)] {activity(&mut r,Some(&world(at,n,t)),at);}
        assert_eq!(r["activity"]["consumed"],true);assert_eq!(r["activity"]["countdown"],true);assert_ne!(r["activity"]["status"],"observed");
        activity(&mut r,Some(&world(100.6,3,0.)),100.6);assert_eq!(r["activity"]["status"],"observed");
        activity(&mut r,None,101.);assert_ne!(r["activity"]["status"],"observed");
        activity(&mut r,Some(&world(101.,3,0.)),105.);assert_eq!(r["activity"]["samples"],0);
    }
    #[test]
    fn report_retains_all_world_and_actor_fields_including_unknowns() {
        let w=world(100.,3,0.);
        let mut r=json!({"checks":[{"id":"owner"},{"id":"target"}]});
        observations(&mut r,&w);
        assert_eq!(r["observations"],json!(&w));
        assert_eq!(r["checks"][0]["value"],json!(w.owner));
        assert_eq!(r["checks"][1]["value"]["actor"],json!(w.target));
        assert_eq!(r["checks"][1]["value"]["selected_target_id"],json!(w.selected_target_id));
    }
    #[test]
    fn changed_owner_or_variant_cannot_complete_previous_activity() {
        let mut r=json!({});activity(&mut r,Some(&world(100.,3,0.)),100.);activity(&mut r,Some(&world(100.2,2,12000.)),100.2);
        let mut w=world(100.4,3,0.);w.owner.handle=vec![9;8];w.hud.as_mut().unwrap().owner_handle=w.owner.handle.clone();
        activity(&mut r,Some(&w),100.4);assert_eq!(r["activity"]["consumed"],false);
    }
}

/// The shared Python reader adds observations through the packaged PatchCheck bridge.
/// Direct native callers retain explicit unknown values rather than inheriting owner success.
pub fn navigation_pending(report: &mut Value) {
    for id in ["navigation", "mount"] {
        value(report, id, Value::Null, Some(false));
        if let Some(row) = report["checks"].as_array_mut().and_then(|rows| rows.iter_mut().find(|r|r["id"]==id)) {
            row["detail"] = json!("공용 경유지 읽기에서 별도 점검 · 카메라/탑승 검증 빌드는 navigation 레지스트리 참조");
        }
    }
    report["navigation"] = json!({"status":"not_observed","value":null,"behavior_verified":false});
}
