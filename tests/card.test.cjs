// Run with node tests/card.test.cjs. No Home Assistant or browser required.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const handlers = {};
const root = {
  addEventListener: (type, fn) => handlers[type] = fn,
  querySelector: () => null
};
let Card;
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../www/chargebuddy-card.js'),'utf8'), {
  HTMLElement: class { set title(v){this.t=String(v)} get title(){return this.t} attachShadow() { return this.shadowRoot = root; } },
  customElements: {get:()=>null, define:(tag, cls)=>Card=cls}, window:{}
});
const card = new Card();
assert.equal(card.getGridOptions().columns,'full');
assert.equal(card.getGridOptions().rows,'auto');
assert.throws(()=>card.setConfig({period:'today'}));
card.setConfig({entities:{month:'sensor.custom'}});
const events = [1,2,3].map(i=>({
  event_id:String(i), start:i===3?'2026-12-01T04:59:00Z':'2026-12-02T12:00:00Z',
  energy_kwh:i,duration_seconds:3600,vehicle:{start_soc:30,end_soc:40,soc_gained_pp:10},
  cost:i===1?{amount:0,currency:'USD'}:null
}));
const report = {count:60,period:'month',period_start:'2026-12-01T05:00:00Z',
  vehicle_name:'<img src=x>',energy_kwh:540,average_power_kw:8,unpriced_count:59,
  costs:[{amount:0,currency:'USD',per_kwh:0,per_session:0}]};
const hass = {config:{time_zone:'America/New_York'},locale:{language:'en-US'},states:{
  'sensor.custom':{state:'540',attributes:report},
  'sensor.chargebuddy_charging_history':{state:'61',attributes:{events}},
  'sensor.chargebuddy_statistics_week':{state:'unknown',attributes:{count:0,period:'week'}},
}};
card.hass=hass;
const shows=s=>assert.ok(root.innerHTML.includes(s),s);
shows('540.00'); shows('2 of 60'); shows('&lt;img src=x&gt;'); shows('$0.00');
assert.equal(card.list.length,2);
const change=(id,value)=>handlers.change({target:{id,value}});
const click=dataset=>handlers.click({target:{closest:()=>({dataset})}});
change('metric','Cost');
click({bar:'1'});
assert.equal(card.selected,'2');
click({tab:'History'});
shows('7:00 AM'); shows('Unpriced');
click({tab:'Stats'});
shows('8.00 kW');
change('period','Week'); shows('No charges');
change('period','Year'); shows('Unavailable');
change('period','Month');
card.hass={...hass,states:{...hass.states,'sensor.custom':{state:'540',attributes:{
  ...report,costs:[{currency:'EUR',count:5,amount:3},{currency:'USD',count:2,amount:1}]
}}}};
shows('EUR · 5 priced'); shows('USD · 2 priced');
const renamed = {
  'sensor.garage_week':{state:'540',attributes:{...report, period:'week'}},
  'sensor.garage_history':hass.states['sensor.chargebuddy_charging_history'],
  'sensor.garage_sync':{state:'2026-12-03T10:00:00Z',attributes:{status:'cannot_connect'}}
};
const entities=Object.fromEntries(Object.keys(renamed).map(id=>
  [id,{platform:'chargebuddy_companion',device_id:'one'}]));
card.setConfig({period:'week'});
card.hass={...hass,states:renamed,entities};
shows('540.00'); shows('cannot connect'); shows('2 of 60'); shows('&lt;img src=x&gt;');
assert.ok(!root.innerHTML.includes('>undefined<'));
card.hass={...hass,states:renamed,entities:{...entities,
  'sensor.other_history':{platform:'chargebuddy_companion',device_id:'two'}}};
shows('Multiple chargers');
card.setConfig({period:'week',entities:{charging_history:'sensor.garage_history'}});
shows('540.00');
console.log('Card rendering checks passed');
