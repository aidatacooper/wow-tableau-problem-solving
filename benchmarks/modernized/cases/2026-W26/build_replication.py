"""Build native Drive Time configuration and independent Superstore masks."""
from pathlib import Path
from cwtwb import TWBEditor
HERE=Path(__file__).resolve().parent; HYPER=HERE/'inputs'/'dc-grocery-clean.hyper'; OUT=HERE/'outputs'; DASH='2026_07_01_WW26_Drive_Time'
def build(output_path=None):
 e=TWBEditor(""); e.set_hyper_connection(str(HYPER))
 primary_source=e.field_registry.datasource_name
 e.add_set('Selected Stores','Object ID')
 for n,f,dt,r,ft in [
  ('Store Location','MAKEPOINT([Latitude],[Longitude])','spatial','measure','nominal'),
  ('Union Station','MAKEPOINT(38.8977, -77.0063)','spatial','measure','nominal'),
  ('# Selected Stores','SUM(IIF([Selected Stores],1,0))','integer','measure','quantitative')]: e.add_calculated_field(n,f,datatype=dt,role=r,field_type=ft)
 mask_source=e.add_hyper_datasource('Orders (Sample - Superstore)',str(HERE/'inputs'/'Orders (Sample - Superstore).hyper'))
 for name,operator in [('DC','='),('Not DC','<>')]:
  e.add_calculated_field(name,f"IF [State/Province] {operator} 'District of Columbia' THEN [State/Province] END",datatype='string',role='dimension',field_type='nominal')
  e.set_field_geographic_role(name,'state')
 e.set_field_geographic_role('Country/Region','country')
 e.select_datasource(primary_source)
 e.add_worksheet('Map')
 e.configure_chart('Map',mark_type='Map',geographic_field='Store Location',map_layer_mode='native',map_layers=[
  {'name':'Store Location','datasource':primary_source,'geometry':'Store Location','detail':'Object ID','geometry_as_detail':True,'color':'Selected Stores','tooltip':['Storename','Address'],'mark_type':'Circle','has_stroke':True,'stroke_color':'#499894','mark_size_value':'1','color_map':{'true':'#499894','false':'#86bcb6'}},
  {'name':'Union Station','datasource':primary_source,'geometry':'Union Station','geometry_as_detail':True,'mark_type':'Shape','mark_color':'#f28e2b','mark_size_value':'2'},
  {'name':'Not DC','datasource':mask_source,'geometry':'Geometry (generated)','detail':['Not DC','Country/Region'],'mark_type':'Map','inert':True,'mark_color':'#f5f5f5','has_stroke':False},
  {'name':'DC','datasource':mask_source,'geometry':'Geometry (generated)','detail':['DC','Country/Region'],'mark_type':'Map','inert':True,'mark_color':'#666666','has_stroke':True,'stroke_color':'#499894'},
 ])
 e.configure_custom_tooltip('Map',[dict(field='ATTR(Storename)',bold=True,fontsize=12),dict(text='\n'),dict(field='ATTR(Address)')],layer_name='Store Location')
 e.configure_custom_tooltip('Map',[dict(text='Union Station',bold=True,fontsize=12,fontcolor='#f28e2b')],layer_name='Union Station')
 e.configure_map_selection('Map')
 # Web Mercator window fitted around the DC border, independent of mask data extent.
 window={'encodings':[dict(field=axis+' (generated)',scope=scope,min=lo,max=hi,range_type='fixed',projection='EPSG:3857',**{'class':'0'})
                 for axis,scope,lo,hi in [('Longitude','cols',-8585200,-8560200),('Latitude','rows',4689900,4721500)]]}
 e.configure_worksheet_style('Map',hide_gridlines=True,hide_borders=True,hide_table_dividers=True,map_style={'map_style':'streets','washout':'0.3'},axis_style=window,panes_style={'1':{'mark_style':{'mark-transparency':'206'}},'2':{'mark_style':{'shape':':filled/asterisk'}},'3':{'mark_style':{'mark-transparency':'255'}},'4':{'mark_style':{'mark-transparency':'0','has-halo':'false'}}})
 e.add_worksheet('KPI')
 e.configure_chart('KPI',mark_type='Text',label='# Selected Stores',tooltip=['COUNTD(Object ID)'])
 e.configure_worksheet_style('KPI',hide_gridlines=True,hide_borders=True,hide_axes=True,hide_table_dividers=True,disable_tooltip=True,background_color='#f5f5f5',pane_cell_style={'text-align':'left','vertical-align':'center'})
 e.configure_custom_label('KPI',[
  dict(text='Total Grocery Stores\nin Washington D.C.\n',fontcolor='#86bcb6',fontsize=15,bold=True),
  dict(field='COUNTD(Object ID)',bold=True,fontsize=34,fontcolor='#86bcb6'),
  dict(text='\n\nSelected Grocery Stores\n',fontcolor='#499894',fontsize=15,bold=True),
  dict(field='# Selected Stores',bold=True,fontsize=34,fontcolor='#499894')])
 def zone(kind,x,y,w,h,**kwargs):
  return dict(type=kind,absolute=dict(x=100*x,y=125*y,w=100*w,h=125*h),**kwargs)
 def txt(x,y,w,h,s,size,bold=False,color='#333333'):
  return zone('text',x,y,w,h,runs=[dict(text=s,font_size=size,bold=bold,font_alignment='0',font_color=color)],style={'background-color':'#f5f5f5'})
 layout={'type':'container','direction':'floating','children':[
  zone('empty',0,0,1000,800,style={'background-color':'#f5f5f5'}),
  zone('worksheet',0,0,617,800,name='Map',show_title=False,fit='entire'),
  txt(625,22,363,34,'#WOW2026 Week 26',15,True),
  txt(625,57,363,80,'Let’s Try the\nDrive Time Area',21,True),
  txt(625,145,374,90,'Select the Drive Time tool in the map toolbar.\nClick and hold, then drag outward from the star.\nRelease to select the grocery stores inside.',10,False,'#666666'),
  zone('worksheet',625,255,370,305,name='KPI',show_title=False,fit='entire'),
  txt(625,660,364,100,'★ Union Station\nChallenge by @yoshi_dataviz\nData from D.C. Grocery Stores',10,False,'#666666')]}
 e.add_dashboard(DASH,width=1000,height=800,layout=layout,worksheet_names=['Map','KPI'])
 e.add_dashboard_set_action(DASH,'Map','Selected Stores',event_type='on-select',caption='Select Stores',clear_option='exclude-all',selection_mode='assign')
 e.set_active_dashboard(DASH)
 out=Path(output_path or OUT/'replicated-workbook.twbx'); out.parent.mkdir(parents=True,exist_ok=True); e.save(out); return out
if __name__=='__main__':
 import sys
 print(build(Path(sys.argv[1]) if len(sys.argv)>1 else OUT/'replicated-workbook.twbx'))
