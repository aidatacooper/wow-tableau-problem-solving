"""Build the single-sheet dashboard with the pinned public SDK."""
from pathlib import Path
from cwtwb import TWBEditor

HERE = Path(__file__).resolve().parent
SHEET = 'Player ages by team'

def build():
    editor = TWBEditor('')
    editor.set_csv_connection(str(HERE/'inputs/players.csv'))
    editor.clear_worksheets()
    editor.add_worksheet(SHEET)
    editor.configure_chart(SHEET, mark_type='Circle', rows=['SUM(Age)'],
        columns=['Postseason','Team Order','SUM(Jitter)'], detail='Player Code',
        tooltip=['ATTR(Name)','ATTR(Team)'], filters=[{'column':'League','values':['AL']}])
    editor.configure_worksheet_style(SHEET, hide_gridlines=True, hide_zeroline=True,
        hide_col_field_labels=True, pane_mark_style={'size':'0.28','mark-color':'#496e85'},
        cell_formats=[{'attr':k,'value':v,'scope':'cols'} for k,v in [('band-level','2'),('band-size','1'),('band-color','#f0f2f3')]],
        axis_style={'encodings':[{'field':'SUM(Age)','attr':'space','class':'0','field-type':'quantitative','min':18,'max':42,'range-type':'fixed','scope':'rows','type':'space'}],
            'per_field':[{'field':'SUM(Jitter)','attr':'display','scope':'cols','value':'false'}]})
    editor.configure_custom_tooltip(SHEET, [{'field':'ATTR(Name)','bold':True},{'text':'\n'},{'field':'ATTR(Team)'},{'text':' | '},{'field':'SUM(Age)'}])
    editor.add_reference_line(SHEET, axis_field='SUM(Age)', value_field='SUM(Age)',
        scope='per-cell', formula='average', label_type='automatic', boxplot=True)
    editor.add_dashboard('2021 MLB player ages',width=1200,height=800,layout={'type':'container','direction':'vertical','children':[
        {'type':'text','text':'2021 MLB player ages by team and playoff status','fixed_size':45},
        {'type':'filter','worksheet':SHEET,'field':'League','mode':'checkdropdown','values':'database','fixed_size':58},
        {'type':'worksheet','name':SHEET,'fit':'entire','show_title':False},
        {'type':'text','text':'Data: Baseball-Reference.com   |   Challenge: Kyle Yetter   |   #WOW2022 Week 12','fixed_size':26}]})
    out=HERE/'outputs/replicated-workbook.twbx'
    editor.save(str(out),validate=False)
    return out

if __name__ == '__main__': print(build())
