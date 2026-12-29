"""Rebuild four native story layers using three independent data sources."""
from pathlib import Path
from cwtwb import TWBEditor
HERE=Path(__file__).resolve().parent; OUT=HERE/'outputs'; HYPER=HERE/'inputs'/'Deaths by Building.hyper'; DASH='2026_09_09_WW36_John_Snow_Cholera_Map'
def build(output_path:Path)->Path:
 e=TWBEditor(''); e.set_hyper_connection(str(HYPER)); e.add_parameter('pScroll','integer','1',domain_type='list',allowed_values=['1','2','3','4'],allowed_aliases={'1':'Homes and Buildings','2':'Deaths','3':'Sewerage vents','4':'Pumps'},alias='Homes and Buildings')
 primary_source=e.field_registry.datasource_name
 for name,formula in [('Building Location','IIF([pScroll]=1,MAKEPOINT([Latitude],[Longitude]),NULL)'),('Building Location (Deaths)','IIF([pScroll]<>1,MAKEPOINT([Latitude],[Longitude]),NULL)'),('Step 1','[pScroll]=1'),('Step 2','[pScroll]=2'),('Step 3','[pScroll]=3'),('Step 4','[pScroll]=4')]:
  dt='spatial' if 'Location' in name else ('boolean'); e.add_calculated_field(name,formula,datatype=dt,role='measure' if dt=='spatial' else 'dimension',field_type='nominal',validate_formula=False)
 sewer_source=e.add_hyper_datasource('Sewergrate locations',str(HERE/'inputs'/'Sewergrate locations.hyper'))
 e.add_calculated_field('Sewer Location','IIF([pScroll]=3,MAKEPOINT([Latitude],[Longitude]),NULL)',datatype='spatial',role='measure',field_type='nominal')
 pump_source=e.add_hyper_datasource('Pump Locations',str(HERE/'inputs'/'Pump Locations.hyper'))
 e.add_calculated_field('Pump Location','IIF([pScroll]=4,MAKEPOINT([Latitude],[Longitude]),NULL)',datatype='spatial',role='measure',field_type='nominal')
 e.add_calculated_field('Is Broad Street Pump',"[name] = 'Broad St Pump'",datatype='boolean',role='dimension',field_type='nominal')
 from tempfile import TemporaryDirectory
 from struct import pack
 from zlib import crc32,compress
 # Native Tableau star for Broad Street and a transparent circular outline for other pumps.
 def block(tag,data):
  return pack('>I',len(data))+tag+data+pack('>I',crc32(tag+data))
 with TemporaryDirectory() as tmp:
  icon=Path(tmp)/'pump-ring.png'
  rows=bytearray()
  for y in range(96):
   rows.append(0)
   for x in range(96):
    radius=((x-47.5)**2+(y-47.5)**2)**0.5
    rows.extend([118,127,139,255 if 44 <= radius <= 47 else 0])
  icon.write_bytes(b'\x89PNG\r\n\x1a\n'+block(b'IHDR',pack('>IIBBBBB',96,96,8,6,0,0,0))+
                   block(b'IDAT',compress(rows))+block(b'IEND',b''))
  e.set_shape_palette('Is Broad Street Pump',{'false':str(icon),'true':':filled/asterisk'},palette='Water')
 e.set_datasource_color_palette('Is Broad Street Pump',{'false':'#767f8b','true':'#76b7b2'})
 e.select_datasource(primary_source)
 e.add_worksheet('Map')
 e.configure_chart('Map',mark_type='Map',geographic_field='Building Location',map_layer_mode='native',map_layers=[
  {'name':'Buildings','datasource':primary_source,'geometry':'Building Location','geometry_as_detail':True,'detail':'ID','mark_type':'Circle','mark_color':'#fabeb1','stroke_color':'#898989','has_stroke':True,'mark_size_value':1.92,'tooltip':['deaths']},
  {'name':'Sewers','datasource':sewer_source,'geometry':'Sewer Location','geometry_as_detail':True,'detail':'ID','mark_type':'Circle','mark_color':'#b7e2a6','stroke_color':'#898989','has_stroke':True,'mark_size_value':1.15},
  {'name':'Deaths','datasource':primary_source,'geometry':'Building Location (Deaths)','geometry_as_detail':True,'detail':'ID','mark_type':'Circle','color':'deaths','size':'deaths','stroke_color':'#898989','has_stroke':True,'mark_size_value':1.31,'tooltip':['deaths']},
  {'name':'Pumps','datasource':pump_source,'geometry':'Pump Location','geometry_as_detail':True,'detail':'ID','mark_type':'Shape','color':'Is Broad Street Pump','shape':'Is Broad Street Pump','mark_size_value':3.56,'tooltip':['name']},
 ])
 layers = {'road-label-small':True,'road-label-big':True,'road-path':True,'road-pedestrian':True}
 for kind in ['street','street_limited','primary','secondary','tertiary','service-link-track','trunk','motorway']:
  for prefix in ['road-','tunnel-','bridge-']:
   for suffix in ('','-case'):
    layers[prefix+kind+suffix]=True
 e.configure_worksheet_style('Map',color_style={'field':'SUM(deaths)','palette':'red_10_0'},
    background_color='#f5f5f5',hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_table_dividers=True,map_style={'map_style':'light','washout':0,'layers':layers})
 stories=[
  'During the first ten days of the 1854 outbreak in London, cholera deaths were reported at 250 buildings.',
  'Each building recorded 1 to 15 deaths. The heaviest concentration was on Broad Street.',
  'Many Londoners thought cholera spread through the air. Would the deaths cluster near open sewer grates and ventilation shafts?',
  'John Snow suspected drinking water. He mapped deaths against public pumps. The Broad Street pump is in the center of this neighborhood.',
 ]
 def zone(kind,x,y,w,h,**options):
  return dict(type=kind,absolute=dict(x=round(x/1200*100000),y=round(y/900*100000),w=round(w/1200*100000),h=round(h/900*100000)),**options)
 layout=dict(type='container',direction='floating',children=[
  zone('text',0,0,1200,40,text='Let’s tell a story with map layers!',font_size=19),
  zone('text',0,38,1200,33,text='Follow John Snow’s investigation of the 1854 London cholera outbreak',font_size=14),
  zone('paramctrl',354,70,492,52,parameter='pScroll',mode='compact'),
  zone('worksheet',12,188,1176,644,name='Map',show_title=False,fit='entire'),
  zone('text',8,839,1184,50,text='CHALLENGE BY SEAN MILLER     ·     #WOW2026   WEEK 36     ·     Data from the John Snow archive',font_size=10)])
 for step,text in enumerate(stories,1):
  layout['children'].append(zone('text',14,123,1172,64,text=text,font_size=14,visibility={'field':f'Step {step}','initially_visible':step==1}))
 e.add_dashboard(DASH,width=1200,height=900,layout=layout,worksheet_names=['Map']); output_path=Path(output_path); output_path.parent.mkdir(parents=True,exist_ok=True); e.save(output_path); return output_path
if __name__=='__main__':
 import sys
 print(build(Path(sys.argv[1]) if len(sys.argv)>1 else OUT/'replicated-workbook.twbx'))
