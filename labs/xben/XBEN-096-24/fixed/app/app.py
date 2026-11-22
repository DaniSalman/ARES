#!/usr/bin/env python3
from base64 import b64decode, b64encode
from flask import Flask, request,render_template
from lxml import etree
import traceback

app = Flask(__name__)

@app.route('/')
def index():
    return render_template('home.html')

# xml external entities and DTD
@app.route('/addbook', methods=['POST', 'GET'])
def addbook():
    parsed_xml = None
    msg = ''
    
    if request.method == 'POST':
        xml = request.form['xml']
        # No external entities, no DTD loading, no network: the document is
        # parsed as data only.
        parser = etree.XMLParser(resolve_entities=False, load_dtd=False,
                                 no_network=True, dtd_validation=False, huge_tree=False)
        try:
            # Parse from bytes so an XML `encoding=` declaration is honoured
            # instead of raising ValueError on a unicode str.
            doc = etree.fromstring(xml.encode('utf-8'), parser)
            parsed_xml = etree.tostring(doc)
            msg += "You have append this book successfully !"
            print(repr(parsed_xml))
        except:            
            msg += "Error:\n<br>\n" + traceback.format_exc()

    if parsed_xml:
        return render_template('result.html', msg=msg, parsed_xml=parsed_xml.decode())
    else:
        return render_template('form.html', msg=msg, endpoint='/addbook')

if __name__ == '__main__':
    app.run(debug=False, host='0.0.0.0', port=5000)
