"""Build WW19 from the extracted Superstore table and a blank workbook."""
from hashlib import sha256
from pathlib import Path

CASE = Path(__file__).resolve().parent
from cwtwb import TWBEditor

CASE = Path(__file__).resolve().parent
GREY, WHITE, PURPLE = '#f5f5f5', '#ffffff', '#675cf3'
METRICS = {'Sales':'SUM(Sales)', 'Orders':'Count of Orders', 'Profit Ratio':'Profit Ratio', 'Profit':'SUM(Profit)'}
FORMULAS = {'Sales':'SUM([Sales])', 'Orders':'COUNTD([Order ID])', 'Profit Ratio':'SUM([Profit])/SUM([Sales])', 'Profit':'SUM([Profit])'}


def panel(direction, children, size=None, color=WHITE):
    return dict(type='container', direction=direction, children=children, fixed_size=size, style={'background-color':color,'margin':0,'padding':0})


def space(size, color):
    return dict(type='empty',fixed_size=size,style={'background-color':color,'margin':0,'padding':0})


def sheet(name, title, fit):
    return dict(type='worksheet',name=name,show_title=title,fit=fit,style={'background-color':WHITE,'padding':10,'margin':0})


def layout():
    header = dict(type='text', runs=[{'text':'#WOW2022 - Week 19\n','bold':True,'font_size':16},{'text':'Can you format the dashboard?','font_size':9}],style={'background-color':GREY,'margin':0,'padding':0})
    buttons = [dict(type='download_button', format=fmt, fixed_size=55,
                    image_path=str(CASE/'icons'/f'{fmt}.png'), tooltip='Download '+label,
                    style={'background-color':GREY,'margin':10,'margin-right':0 if fmt=='powerpoint' else 10})
               for fmt,label in [('image','Image'),('pdf','PDF'),('powerpoint','PowerPoint')]]
    header = panel('horizontal',[header,*buttons],55,GREY)
    cards=[]
    for name in METRICS:
        if cards:
            cards.append(space(10,GREY))
        number = sheet(name+' KPI', False, 'entire')
        number['fixed_size'] = 75
        bars = sheet(name, False, 'entire')
        for child in (number, bars):
            child['style']['margin-left'] = 10
        cards.append(panel('vertical', [number, bars], color=PURPLE))
    table = panel('vertical',[space(10,PURPLE),sheet('Products',False,'width')])
    body = panel('horizontal',[panel('vertical',cards,300),space(10,GREY),table])
    inner = panel('vertical',[space(30,GREY),header,space(25,GREY),body,space(30,GREY)],color=GREY)
    padded = panel('horizontal',[space(30,GREY),inner,space(30,GREY)],color=GREY)
    centre = panel('horizontal',[space(20,WHITE),padded,space(20,WHITE)])
    return panel('vertical',[space(20,WHITE),centre,dict(type='text',text='CHALLENGE BY LUKE STANKE     |     WORKOUT WEDNESDAY 2022',font_size=8,fixed_size=20)])


def build():
    book = TWBEditor('')
    book.set_hyper_connection(str(next((CASE/'inputs').glob('*.hyper'))))
    book.clear_worksheets()
    for field in ('Sales', 'Profit'):
        book.set_field_format(field, 'n#,##0')
    book.add_calculated_field('Count of Orders',FORMULAS['Orders'],datatype='integer')
    book.add_calculated_field('Profit Ratio',FORMULAS['Profit Ratio'],default_format='p0.0%')
    for name, measure in METRICS.items():
        total = 'All '+name
        fmt = 'p0.0%' if name=='Profit Ratio' else 'n#,##0'
        book.add_calculated_field(total,'{ FIXED : '+FORMULAS[name]+' }',default_format=fmt)
        book.add_worksheet(name)
        book.configure_chart(name,'Bar',columns=['MONTH(Order Date)'],rows=[measure],detail=f'MIN({total})')
        book.configure_worksheet_style(name,hide_row_label="MONTH(Order Date)",hide_axes=True,hide_gridlines=True,hide_zeroline=True,hide_borders=True,hide_col_field_labels=True,hide_row_field_labels=True,pane_mark_style={'mark-color':'#afaaf3','size':'0.55'})
        number = name+' KPI'
        book.add_worksheet(number)
        book.configure_chart(number, 'Text', label=measure, label_runs=[
            {'text': name.upper()+chr(10), 'fontsize': 9},
            {'field': measure, 'fontsize': 15, 'bold': True}])
        book.configure_worksheet_style(number, hide_axes=True, hide_gridlines=True,
            hide_borders=True, pane_cell_style={'text-align':'left'},
            pane_datalabel_style={'text-align':'left'}, pane_mark_style={'mark-labels-show':'true'})
    book.add_worksheet('Products')
    fields = ['SUM(Sales)','SUM(Profit)','Count of Orders','Profit Ratio']
    book.configure_chart('Products','Square',rows=['Product Name'],measure_values=fields,color='Multiple Values',separate_measure_domains=True,sort_descending='SUM(Sales)',sort_field='Product Name')
    for field, colors, steps in zip(fields,[[WHITE,PURPLE],[WHITE,WHITE],[WHITE,WHITE],['#9a1500',WHITE,'#777777']],[8,2,2,8]):
        opts={'field':field,'colors':colors,'num_steps':steps}
        if field=='Profit Ratio':
            opts['palette_type'] = 'ordered-diverging'
            opts['colors'] = '#9a1500 #9f220e #a5301e #ab3f2e #b04f40 #b66053 #bc7266 #c2857b #c79891 #cdada8 #d3c2c0 #d9d9d9 #d0d0d0 #c7c7c7 #bebebe #b5b5b5 #acacac #a3a3a3 #9a9a9a #919191 #888888 #7f7f7f #777777'.split()
        book.configure_worksheet_style('Products',color_style=opts,hide_band_color=True)
    book.configure_worksheet_style('Products',
        pane_mark_style={'mark-labels-show': 'true'},
        pane_datalabel_style={'color-mode': 'auto', 'font-size': 9},
        label_formats=[{'field': 'Product Name', 'text-align': 'left', 'font-size': 9}],
        pane_cell_style={'text-align': 'right', 'font-size': 9, 'font-weight': 'normal'})
    book.configure_worksheet_style('Products',cell_formats=[{'height':40}],header_formats=[{'width':260,'height':40}],table_dividers=[{'scope':'rows','div_level':1,'stroke_color':'#e6e6e6'}])
    book.add_dashboard('Dashboard Format',1100,850,layout=layout(),worksheet_names=[*METRICS, *(name+' KPI' for name in METRICS), 'Products'])
    book.set_active_dashboard('Dashboard Format')
    out=CASE/'outputs'/'replicated-workbook.twbx'
    out.parent.mkdir(exist_ok=True)
    book.save(out)
    return out


if __name__=='__main__':
    print(build())
