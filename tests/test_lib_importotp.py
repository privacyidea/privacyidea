"""
This test file tests the lib.importotp

"""
import gnupg
import unittest

from .base import MyTestCase
from privacyidea.lib.importotp import (parseOATHcsv, parseYubicoCSV,
                                       parseSafeNetXML,
                                       parsePSKCdata, GPGImport)
from privacyidea.lib.config import get_token_classes
from privacyidea.lib.error import TokenImportException
from privacyidea.lib.token import remove_token
from privacyidea.lib.token import get_one_token, import_token, init_token
from privacyidea.lib.importotp import export_pskc
from privacyidea.lib.utils import hexlify_and_unicode

try:
    _g = gnupg.GPG()
    gpg_available = True
except OSError as _e:
    gpg_available = False

XML_PSKC_PASSWORD_PREFIX = """<?xml version="1.0" encoding="UTF-8"?>
  <KeyContainer
    xmlns="urn:ietf:params:xml:ns:keyprov:pskc"
    xmlns:xenc11="http://www.w3.org/2009/xmlenc11#"
    xmlns:pkcs5=
    "http://www.rsasecurity.com/rsalabs/pkcs/schemas/pkcs-5v2-0#"
    xmlns:xenc="http://www.w3.org/2001/04/xmlenc#" Version="1.0">
      <EncryptionKey>
          <xenc11:DerivedKey>
              <xenc11:KeyDerivationMethod
                Algorithm=
   "http://www.rsasecurity.com/rsalabs/pkcs/schemas/pkcs-5v2-0#pbkdf2">
                  <pkcs5:PBKDF2-params>
                      <Salt>
                          <Specified>Ej7/PEpyEpw=</Specified>
                      </Salt>
                      <IterationCount>1000</IterationCount>
                      <KeyLength>16</KeyLength>
                      <PRF/>
                  </pkcs5:PBKDF2-params>
              </xenc11:KeyDerivationMethod>
              <xenc:ReferenceList>
                  <xenc:DataReference URI="#ED"/>
              </xenc:ReferenceList>
              <xenc11:MasterKeyName>My Password 1</xenc11:MasterKeyName>
          </xenc11:DerivedKey>
      </pskc:EncryptionKey>
      <pskc:MACMethod
          Algorithm="http://www.w3.org/2000/09/xmldsig#hmac-sha1">
          <pskc:MACKey>
              <xenc:EncryptionMethod
              Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>
              <xenc:CipherData>
                  <xenc:CipherValue>
  2GTTnLwM3I4e5IO5FkufoOEiOhNj91fhKRQBtBJYluUDsPOLTfUvoU2dStyOwYZx
                  </xenc:CipherValue>
              </xenc:CipherData>
          </pskc:MACKey>
      </pskc:MACMethod>
      <pskc:KeyPackage>
          <pskc:DeviceInfo>
              <pskc:Manufacturer>TokenVendorAcme</pskc:Manufacturer>
              <pskc:SerialNo>987654321</pskc:SerialNo>
          </pskc:DeviceInfo>
          <pskc:CryptoModuleInfo>
              <pskc:Id>CM_ID_001</pskc:Id>
          </pskc:CryptoModuleInfo>
          <pskc:Key Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp" Id="123456">
              <pskc:Issuer>Example-Issuer</pskc:Issuer>
              <pskc:AlgorithmParameters>
                  <pskc:ResponseFormat Length="8" Encoding="DECIMAL"/>
              </pskc:AlgorithmParameters>
              <pskc:Data>
                  <pskc:Secret>
                  <pskc:EncryptedValue Id="ED">
                      <xenc:EncryptionMethod
                          Algorithm=
  "http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>
                          <xenc:CipherData>
                              <xenc:CipherValue>
        oTvo+S22nsmS2Z/RtcoF8Hfh+jzMe0RkiafpoDpnoZTjPYZu6V+A4aEn032yCr4f
                          </xenc:CipherValue>
                      </xenc:CipherData>
                      </pskc:EncryptedValue>
                      <pskc:ValueMAC>LP6xMvjtypbfT9PdkJhBZ+D6O4w=
                      </pskc:ValueMAC>
                  </pskc:Secret>
              </pskc:Data>
          </pskc:Key>
      </pskc:KeyPackage>
  </pskc:KeyContainer>"""

XML_PSKC = '''<?xml version="1.0" encoding="UTF-8"?>
<KeyContainer Version="1.0" xmlns ="urn:ietf:params:xml:ns:keyprov:pskc">
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>Feitian Technology Co.,Ltd</Manufacturer>
      <SerialNo>1000133508267</SerialNo>
    </DeviceInfo>
    <Key Id="1000133508267" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp">
      <AlgorithmParameters>
        <Suite>sha256</Suite>
        <ResponseFormat Length="6" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>PuMnCivln/14Ii3DNhR4/1zGN5A=</PlainValue>
        </Secret>
        <Counter>
          <PlainValue>0</PlainValue>
        </Counter>
      </Data>
      <Policy>
        <StartDate>2012-08-01T00:00:00Z</StartDate>
        <ExpiryDate>2037-12-31T00:00:00Z</ExpiryDate>
      </Policy>
    </Key>
  </KeyPackage>
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>Feitian Technology Co.,Ltd</Manufacturer>
      <SerialNo>1000133508255</SerialNo>
    </DeviceInfo>
    <Key Id="1000133508255" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp">
      <AlgorithmParameters>
        <ResponseFormat Length="6" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>wRjcslncyKj//L1oaDVQbAvCNnI=</PlainValue>
        </Secret>
        <Counter>
          <PlainValue>0</PlainValue>
        </Counter>
      </Data>
      <Policy>
        <StartDate>2012-08-01T00:00:00Z</StartDate>
        <ExpiryDate>2037-12-31T00:00:00Z</ExpiryDate>
      </Policy>
    </Key>
  </KeyPackage>
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>Feitian Technology Co.,Ltd</Manufacturer>
      <SerialNo>2600124809778</SerialNo>
    </DeviceInfo>
    <Key Id="2600124809778" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:totp">
      <AlgorithmParameters>
        <ResponseFormat Length="6" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>MRffGnGNJKmo8uSW313HCvGNIYM=</PlainValue>
        </Secret>
        <Time>
          <PlainValue>0</PlainValue>
        </Time>
        <TimeInterval>
          <PlainValue>60</PlainValue>
        </TimeInterval>
      </Data>
      <Policy>
        <StartDate>2012-08-01T00:00:00Z</StartDate>
        <ExpiryDate>2037-12-31T00:00:00Z</ExpiryDate>
      </Policy>
    </Key>
  </KeyPackage>
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>Feitian Technology Co.,Ltd</Manufacturer>
      <SerialNo>2600124809787</SerialNo>
    </DeviceInfo>
    <Key Id="2600124809787" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:totp">
      <AlgorithmParameters>
        <ResponseFormat Length="6" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>9O9PX9g20x74kIcaLLrGiwMUReM=</PlainValue>
        </Secret>
        <Time>
          <PlainValue>0</PlainValue>
        </Time>
        <TimeInterval>
          <PlainValue>60</PlainValue>
        </TimeInterval>
      </Data>
      <Policy>
        <StartDate>2012-08-01T00:00:00Z</StartDate>
        <ExpiryDate>2037-12-31T00:00:00Z</ExpiryDate>
      </Policy>
    </Key>
  </KeyPackage>
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>Feitian Technology Co.,Ltd</Manufacturer>
      <SerialNo>2600135004012</SerialNo>
    </DeviceInfo>
    <Key Id="2600135004012" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:totp">
      <AlgorithmParameters>
        <ResponseFormat Length="6" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>A0DxFX1zRVTsxJlMKFsDXuNQYcI=</PlainValue>
        </Secret>
        <Time>
          <PlainValue>0</PlainValue>
        </Time>
        <TimeInterval>
          <PlainValue>60</PlainValue>
        </TimeInterval>
      </Data>
      <Policy>
        <StartDate>2012-08-01T00:00:00Z</StartDate>
        <ExpiryDate>2037-12-31T00:00:00Z</ExpiryDate>
      </Policy>
    </Key>
  </KeyPackage>
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>Feitian Technology Co.,Ltd</Manufacturer>
      <SerialNo>2600135004013</SerialNo>
    </DeviceInfo>
    <Key Id="2600135004013" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:totp">
      <AlgorithmParameters>
        <ResponseFormat Length="6" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>NSLuCF/qeQPsqY7Sod4anJMjIBg=</PlainValue>
        </Secret>
        <Time>
          <PlainValue>0</PlainValue>
        </Time>
        <TimeInterval>
          <PlainValue>60</PlainValue>
        </TimeInterval>
        <Counter>
          <PlainValue>121212</PlainValue>
        </Counter>
        <TimeDrift>
            <PlainValue>-122</PlainValue>
        </TimeDrift>
      </Data>
      <Policy>
        <StartDate>2012-08-01T00:00:00Z</StartDate>
        <ExpiryDate>2037-12-31T00:00:00Z</ExpiryDate>
      </Policy>
    </Key>
  </KeyPackage>
  <KeyPackage>
    <DeviceInfo>
      <Manufacturer>privacyIDEA rocks</Manufacturer>
      <SerialNo>PW001</SerialNo>
    </DeviceInfo>
    <Key Id="PW001" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:pw">
      <AlgorithmParameters>
        <ResponseFormat Length="12" Encoding="DECIMAL"/>
      </AlgorithmParameters>
      <Data>
        <Secret>
          <PlainValue>MTIzNDU2Nzg5MDEy</PlainValue>
        </Secret>
      </Data>
    </Key>
  </KeyPackage>
</KeyContainer>
'''

# AES preshared key encrypted PSKC file according to
# http://tools.ietf.org/html/rfc6030#section-6.1
XML_PSKC_AES = '''
<?xml version="1.0" encoding="UTF-8"?>
 <KeyContainer Version="1.0"
     xmlns="urn:ietf:params:xml:ns:keyprov:pskc"
     xmlns:ds="http://www.w3.org/2000/09/xmldsig#"
     xmlns:xenc="http://www.w3.org/2001/04/xmlenc#">
     <EncryptionKey>
         <ds:KeyName>Pre-shared-key</ds:KeyName>
     </EncryptionKey>
     <MACMethod Algorithm="http://www.w3.org/2000/09/xmldsig#hmac-sha1">
         <MACKey>
             <xenc:EncryptionMethod
             Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>
             <xenc:CipherData>
                 <xenc:CipherValue>
     ESIzRFVmd4iZABEiM0RVZgKn6WjLaTC1sbeBMSvIhRejN9vJa2BOlSaMrR7I5wSX
                 </xenc:CipherValue>
             </xenc:CipherData>
         </MACKey>
     </MACMethod>
     <KeyPackage>
         <DeviceInfo>
             <Manufacturer>Manufacturer</Manufacturer>
             <SerialNo>987654321</SerialNo>
         </DeviceInfo>
         <CryptoModuleInfo>
             <Id>CM_ID_001</Id>
         </CryptoModuleInfo>
         <Key Id="12345678"
             Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp">
             <Issuer>Issuer</Issuer>
             <AlgorithmParameters>
                 <ResponseFormat Length="8" Encoding="DECIMAL"/>
             </AlgorithmParameters>
             <Data>
                 <Secret>
                     <EncryptedValue>
                         <xenc:EncryptionMethod
             Algorithm="http://www.w3.org/2001/04/xmlenc#aes128-cbc"/>
                         <xenc:CipherData>
                             <xenc:CipherValue>
     AAECAwQFBgcICQoLDA0OD+cIHItlB3Wra1DUpxVvOx2lef1VmNPCMl8jwZqIUqGv
                             </xenc:CipherValue>
                         </xenc:CipherData>
                     </EncryptedValue>
                     <ValueMAC>Su+NvtQfmvfJzF6bmQiJqoLRExc=
                     </ValueMAC>
                 </Secret>
                 <Counter>
                     <PlainValue>0</PlainValue>
                 </Counter>
             </Data>
         </Key>
     </KeyPackage>'''

DATDATA = '''
# ===== SafeWord Authenticator Records $Version: 100$ =====
dn: sccAuthenticatorId=RAINER01
objectclass: sccCompatibleToken
sccAuthenticatorId: RAINER01
sccTokenType: eToken-PASS-ES
sccTokenData: sccKey=E26BF3661C254BBAB7370296A6DE60D7AC8E0141;sccMode=E;sccPwLen=6;sccVer=6.20;
sccSignature:MC0CFGxPAjrb0zg7MwFzrPibnC70klMnAhUAwZzVdGBaKGjA0djXrGuv6ejTtII=

dn: sccAuthenticatorId=RAINER02
objectclass: sccCompatibleToken
sccAuthenticatorId: RAINER02
sccTokenType: eToken-PASS-TS
sccTokenData: sccKey=535CC2CB9DEA0B55B0A2D585EAB648EBCE73AC8B;sccMode=T;sccPwLen=6;sccVer=6.20;sccTick=30;sccPrTime=2013/03/12 00:00:00
sccSignature: MC4CFQDju23MCRqmkWC7Z9sVDB0y0TeEOwIVAOIibmqMFxhPiY7mLlkt5qmRT/xn        '''

YUBIKEY_CSV = '''
        Static Password: Scan Code,17.04.12 12:25,1,051212172c092728,,,,,0,0,0,0,0,0,0,0,0,0
        Static Password: Scan Code,17.04.12 12:27,1,282828051212172c092728,,,,,0,0,0,0,0,0,0,0,0,0
        LOGGING START,17.04.12 12:29
        Static Password: Scan Code,17.04.12 12:29,1,2828282828051212172c092728,,,,,0,0,0,0,0,0,0,0,0,0
        LOGGING START,11.12.13 16:43
        Yubico OTP,11.12.13 16:43,1,cccccccirblh,b321173a2fb8,6faa3ce885fcd5eda7efa5195e5a5d44,,,0,0,0,0,0,0,0,0,0,1
        Yubico OTP,11.12.13 16:43,1,ccccccbgbhkl,9b19889fc5c1,11261596dbbeae6538b26ce0cfd4f9c9,,,0,0,0,0,0,0,0,0,0,1
        LOGGING START,11.12.13 18:55
        OATH-HOTP,11.12.13 18:55,1,cccccccccccc,,916821d3a138bf855e70069605559a206ba854cd,,,0,0,0,6,0,0,0,0,0,0
        LOGGING START,11.12.13 18:58
        Yubico OTP,11.12.13 18:58,1,,,a54c68c7c3d5a1fec8a0c85b8d60765b,,,0,0,0,0,0,0,0,0,0,0
        LOGGING START,11.12.13 19:00
        OATH-HOTP,11.12.13 19:00,1,cccccccccccc,,1390612c06ec6dd0fa077ce99bf9c86d2c058f42,,,0,0,0,6,0,0,0,0,0,0
        LOGGING START,11.12.13 19:01
        OATH-HOTP,11.12.13 19:01,1,,,d41845578effd750887edc70f04df754603e2b63,,,0,0,0,6,0,0,0,0,0,0
        LOGGING START,11.12.13 19:05
        Static Password: Scan Code,11.12.13 19:05,1,040716040416070416041607041607,,,,,0,0,0,0,0,0,0,0,0,0
        LOGGING START,11.12.13 19:06
        Static Password: Scan Code,11.12.13 19:06,1,1e1f201a1407048796,,,,,0,0,0,0,0,0,0,0,0,0
        Static Password: Scan Code,11.12.13 19:06,1,1e1f201a1407048796,,,,,0,0,0,0,0,0,0,0,0,0
        LOGGING START,11.12.13 19:07
        Static Password,11.12.13 19:07,1,,ba23877e747c,fe8abdf8c0c9b6ad6a1daabefa4d50b3,,,0,0,0,0,0,0,0,0,0,0
        Static Password,11.12.13 19:08,1,,d5a3d50327dc,0e8e37b0e38b314a56748c030f58d21d,,,0,0,0,0,0,0,0,0,0,0
        Static Password,11.12.13 19:08,1,cccc,d5a3d50327dc,
        0e8e37b0e38b314a56748c030f58d21d,,,0,0,0,0,0,0,0,0,0,0
# Traditional Format:
Yubico OTP,12/11/2013 11:10,1,vvgutbiedkvi,ab86c04de6a3,d26a7c0f85fdda28bd816e406342b214,,,0,0,0,0,0,0,0,0,0,0
OATH-HOTP,11.12.13 18:55,1,cccccccccccc,,916821d3a138bf855e70069605559a206ba854cd,,,0,0,0,6,0,0,0,0,0,0
Static Password,11.12.13 19:08,1,,d5a3d50327dc,0e8e37b0e38b314a56748c030f58d21d,,,0,0,0,0,0,0,0,0,0,0
# Yubico Format:
# OATH mode
508327,,0,69cfb9202438ca68964ec3244bfa4843d073a43b,,2013-12-12T08:41:07,
1382042,,0,bf7efc1c8b6f23604930a9ce693bdd6c3265be00,,2013-12-12T08:41:17,
# Yubico mode
508328,cccccccccccc,83cebdfb7b93,a47c5bf9c152202f577be6721c0113af,,2013-12-12T08:43:17,
# static mode
508329,,,9e2fd386224a7f77e9b5aee775464033,,2013-12-12T08:44:34,
        '''

# see https://github.com/privacyidea/privacyidea/issues/2594
YUBIKEY_PSKC_TOTP = '''
<?xml version="1.0" encoding="UTF-8"?>
<KeyContainer Version="1.0"
    xmlns="urn:ietf:params:xml:ns:keyprov:pskc">
    <KeyPackage>
        <DeviceInfo>
            <Manufacturer>Yubico</Manufacturer>
            <SerialNo>10944003</SerialNo>
        </DeviceInfo>
        <CryptoModuleInfo>
            <Id>2</Id>
        </CryptoModuleInfo>
        <Key Id="10944003:2" Algorithm="http://www.yubico.com/#yubikey-aes">
            <AlgorithmParameters>
                <ResponseFormat Length="44" Encoding="ALPHANUMERIC"/>
            </AlgorithmParameters>
            <Data>
                <Secret>
                    <PlainValue>MueRkgTdEbfhBzkRMXgsug==</PlainValue>
                </Secret>
            </Data>
            <UserId>CN=vvdbcihejbhd, UID=3a230e05b9b8</UserId>
        </Key>
    </KeyPackage>
'''

# see https://github.com/privacyidea/privacyidea/issues/2594
YUBIKEY_PSKC_HOTP = '''
<KeyContainer Version="1.0"
    xmlns="urn:ietf:params:xml:ns:keyprov:pskc">
    <KeyPackage>
        <DeviceInfo>
            <Manufacturer>Yubico</Manufacturer>
            <SerialNo>10944003</SerialNo>
        </DeviceInfo>
        <CryptoModuleInfo>
            <Id>1</Id>
        </CryptoModuleInfo>
        <Key Id="10944003:1" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp">
            <AlgorithmParameters>
                <ResponseFormat Length="6" Encoding="DECIMAL"/>
            </AlgorithmParameters>
            <Data>
                <Secret>
                    <PlainValue>Sl+TPnYomz6VZSlbtDq7BxBNv0U=</PlainValue>
                </Secret>
                <Counter>
                    <PlainValue>0</PlainValue>
                </Counter>
            </Data>
        </Key>
    </KeyPackage>
'''

ALADDINXML = '''
        <Tokens>
        <Token serial="00040008CFA5">
        <CaseModel>5</CaseModel>
        <Model>101</Model>
        <ProductionDate>02/19/2009</ProductionDate>
        <ProductName>Safeword Alpine</ProductName>
        <Applications>
        <Application ConnectorID="{ab1397d2-ddb6-4705-b66e-9f83f322deb9}">
        <Seed>123412354</Seed>
        <MovingFactor>1</MovingFactor>
        </Application>
        </Applications>
        </Token>

        <Token serial="00040008CFA52">
        <CaseModel>5</CaseModel>
        <Model>101</Model>
        <ProductionDate>02/19/2009</ProductionDate>
        <ProductName>Safeword Alpine</ProductName>
        <Applications>
        <Application ConnectorID="{ab1397d2-ddb6-4705-b66e-9f83f322deb9}">
        <Seed>123456</Seed>
        <MovingFactor>1</MovingFactor>
        </Application>
        </Applications>
        </Token>

        <Token info="token without serial">
        <CaseModel>5</CaseModel>
        <Model>101</Model>
        <ProductionDate>02/19/2009</ProductionDate>
        <ProductName>Safeword Alpine</ProductName>
        <Applications>
        <Application ConnectorID="{ab1397d2-ddb6-4705-b66e-9f83f322deb9}">
        <Seed>123456</Seed>
        <MovingFactor>1</MovingFactor>
        </Application>
        </Applications>
        </Token>

        <Token serial="token_without_seed">
        <CaseModel>5</CaseModel>
        <Model>101</Model>
        <ProductionDate>02/19/2009</ProductionDate>
        <ProductName>Safeword Alpine</ProductName>
        <Applications>
        <Application ConnectorID="{ab1397d2-ddb6-4705-b66e-9f83f322deb9}">
        <MovingFactor>1</MovingFactor>
        </Application>
        </Applications>
        </Token>

        <Token serial="sha256">
        <CaseModel>5</CaseModel>
        <Model>101</Model>
        <ProductionDate>02/19/2009</ProductionDate>
        <ProductName>Safeword Alpine</ProductName>
        <Applications>
        <Application ConnectorID="{ab1397d2-ddb6-4705-b66e-9f83f322deb9}">
        <seed>1234567890123456789012345678901234567890123456789012345678901234
        </seed>
        <MovingFactor>1</MovingFactor>
        </Application>
        </Applications>
        </Token>

        </Tokens>
        '''

ALADDINXML_WITHOUT_TOKENS = '''
        <Token serial="00040008CFA5">
        <CaseModel>5</CaseModel>
        <Model>101</Model>
        <ProductionDate>02/19/2009</ProductionDate>
        <ProductName>Safeword Alpine</ProductName>
        <Applications>
        <Application ConnectorID="{ab1397d2-ddb6-4705-b66e-9f83f322deb9}">
        <Seed>123412354</Seed>
        <MovingFactor>1</MovingFactor>
        </Application>
        </Applications>
        </Token>
        '''

# A TOTP Key in plain text with the serial S1. The fields take the values of the elements.
PSKC_TOTP_TEMPLATE = ('<?xml version="1.0" encoding="UTF-8"?>'
                      '<KeyContainer Version="1.0" xmlns="urn:ietf:params:xml:ns:keyprov:pskc">{before}'
                      '<KeyPackage><DeviceInfo><SerialNo>S1</SerialNo></DeviceInfo>'
                      '<Key Id="S1" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:totp">'
                      '<AlgorithmParameters><ResponseFormat Length="{length}" Encoding="DECIMAL"/>'
                      '</AlgorithmParameters>'
                      '<Data><Secret><PlainValue>MTIzNDU2Nzg5MDEyMzQ1Njc4OTA=</PlainValue></Secret>'
                      '<Counter><PlainValue>{counter}</PlainValue></Counter>'
                      '<TimeInterval><PlainValue>{interval}</PlainValue></TimeInterval>'
                      '<TimeDrift><PlainValue>{drift}</PlainValue></TimeDrift></Data></Key>{inside}</KeyPackage>'
                      '</KeyContainer>')


def pskc_totp(length: str = "6", counter: str = "0", interval: str = "30", drift: str = "0", before: str = "",
              inside: str = "") -> str:
    return PSKC_TOTP_TEMPLATE.format(length=length, counter=counter, interval=interval, drift=drift, before=before,
                                     inside=inside)


PSKC_CONTAINER = ('<?xml version="1.0" encoding="UTF-8"?>'
                  '<KeyContainer Version="1.0" xmlns="urn:ietf:params:xml:ns:keyprov:pskc">{packages}</KeyContainer>')


def pskc_key(serial: str, token_type: str, length: str = "6", data: str = "") -> str:
    """A KeyPackage with a plain secret and the given elements in Data."""
    return (f'<KeyPackage><Key Id="{serial}" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:{token_type}">'
            f'<AlgorithmParameters><ResponseFormat Length="{length}" Encoding="DECIMAL"/></AlgorithmParameters>'
            f'<Data><Secret><PlainValue>MTIzNDU2Nzg5MDEyMzQ1Njc4OTA=</PlainValue></Secret>{data}</Data></Key>'
            '</KeyPackage>')


OATHCSV = '''
        tok1, 1212
        tok2, 1212, totp, 6
        tok3, 1212, hotp, 8
        tok4, 1212, totp, 8, 60

        tok5, 12345678901234567890123456789023
        # this is a comment
        # a serial without an OTP key will not create a token
        serialX
        # A HOTP token with a counter
        tok6, 1212, hotp, 6, 345
        '''
OATHCSV_USER = """# version:2
user1, resolver1, realm1, tok1, 1212, hotp
# the following line will be ignored, since it has an empty serial
user2, resolver2, realm2, , 3434, hotp
user3, resolver3, realm3, tok3, 1212, totp
"""

# Encrypted Hallo
HALLO_PAYLOAD = """-----BEGIN PGP MESSAGE-----
Version: GnuPG v1

hQEMA30gYwsHth71AQgA37PwDQgkOsg5jQ/PBTn1sqpLg4mwN/H2H1zXHEbF2h4U
c4RnXqn7WI+07aJPDMDq8t65WZ5Idh1OoLy0jBWYkuH9Ke6WUAi1tqxIdymFaOhB
eG1ij9TvS6BmAqnTUsTthLcbKSwypTL0E+VPPHm8UwuKsiHbru7uA5G7qQttL+LO
Pyeq0iCGdyUJ9jJJxBn5mS6FjL93YRy6Fl+G4FoOskH+6wMGfvk4oJjdj57en60b
Xx+6C37LJJu4KdzYzNyNUCLN/CRZNYjHNQr0ESd+j4GF6Yfk0xpNBCN/HrylV5Mv
tcPmJEfH90j8xqkesk2BCPYIAsYnO8StXY7hp8C8f9JBAYGAx9RU13m5QO3KEe1A
NkF2Y4A+4SAnwNz++4sdlv4js5WWqt5rFy77AvxipqdP0R9DTctHLOKE22n3wVIx
aU8=
=7t48
-----END PGP MESSAGE-----
"""

WRONG_PAYLOAD = """-----BEGIN PGP MESSAGE-----
Version: GnuPG v1

hQIMA6VkLMJdIi3UARAAyBqTWHnWBEXXoD3EyiikfXFCi7SyxyxwxhpYtFiqgDSw
YrQh0Lyz7F+S8YFeiJGqXtecfnEl4eN4S5RPl+PCHk+UknyAvGXDWhptsBrmLWpO
UqcrSYXTN7bVL1s0gLTVci/8SOQwnYVz/DfOt9jOp7/t8h392pmJQ2OqiMy124ir
Sijmgwcl349JV2XieyUYEap7IYTjBv0ZlVVtTHgAfOua8wgM6RRwYNn5jd6k74pk
vDRRVNWgE7xHXz+oZDcH+L/qd2nF9aRZuWIlKvRk2P/7IJAnY6alP3bezBfT7oeJ
+WiPXO3j45NzYcmf/KwwP6fsBkVfh5GlJ/5ty3yghb3qXO9ZIDJ3cdmYhnACSDGt
tq9yE0e89nTcfdexHQe9SlS6+2RpCUyNFeqFo4nGLLP3n4zV+TPAQbxFvTPjSCCC
1pUx4W+1Ni5kQQiwTcTafFcHC40NiRG6i/rEE9FpL+lInxMjz2JWoWG4QFuRgkKV
6Nd+94m3fBbE4hLBPLKwizYQOZ3mgFiib+49BUBJ4TzMIz1PGKSnEtv6JokBRHXU
Kt96dCmFCU/ZLqisVNEaavAO2xlhyAvL2y6NRddxx7l8bwcsdqyfKwEPq6/Lwh5r
/op4uA37cnsKb/q7DEtCT0YhAi6Qp2thz+zEIV2V5tY8KBlKreGA4U8cTtFIiqbS
QQE2XQNVA91btRjdLJLEE4tSYVMVj77nfncF7fdkSXvfCCbaWo4fZhLKHV12pu0O
OvZnz1B26AngXLfkXPL7IHof
=u+I4
-----END PGP MESSAGE-----
"""


class ImportOTPTestCase(MyTestCase):

    def test_00_import_oath(self):
        tokens = parseOATHcsv(OATHCSV)
        self.assertTrue(len(tokens) == 6, len(tokens))
        self.assertTrue("tok1" in tokens, tokens)
        self.assertTrue("tok2" in tokens, tokens)
        self.assertTrue("tok3" in tokens, tokens)
        self.assertTrue("tok4" in tokens, tokens)
        self.assertTrue("tok5" in tokens, tokens)
        self.assertTrue("tok6" in tokens, tokens)
        self.assertEqual(tokens["tok6"]["counter"], 345)
        # The TOTP token does contain the timeStep but no counter
        self.assertEqual(tokens["tok4"]["timeStep"], 60)
        self.assertNotIn("counter", tokens["tok4"])

    def test_00_import_oath_is_not_logged(self):
        # A line of the file holds the OTP key of a token. Reading it logs the serial and the type only.
        with self.assertLogs("privacyidea.lib.importotp", level="DEBUG") as captured:
            parseOATHcsv(OATHCSV)
        output = "\n".join(captured.output)
        self.assertIn("read the line of the token tok5 of type hotp", output)
        self.assertNotIn("12345678901234567890123456789023", output)

        # The content is also hidden when it is passed by keyword
        with self.assertLogs("privacyidea.lib.importotp", level="DEBUG") as captured:
            parseOATHcsv(csv=OATHCSV)
        output = "\n".join(captured.output)
        self.assertNotIn("12345678901234567890123456789023", output)
        self.assertNotIn("Could not hide", output)

    def test_00_import_oath_user(self):
        tokens = parseOATHcsv(OATHCSV_USER)
        self.assertEqual(len(tokens), 2)
        self.assertTrue("tok1" in tokens)
        self.assertTrue("tok3" in tokens)
        self.assertEqual(tokens.get("tok1").get("user").get("username"), "user1")
        self.assertEqual(tokens.get("tok1").get("user").get("resolver"), "resolver1")
        self.assertEqual(tokens.get("tok3").get("user").get("resolver"), "resolver3")

    def test_00_import_oath_unknown_token_type(self):
        with self.assertRaisesRegex(TokenImportException, "Unknown token type in line 2."):
            parseOATHcsv("tok1, 1212, hotp, 6\ntok2, 1212, nosuchtype, 6\n")

    def test_00_import_oath_broken_lines(self):
        # The message names the line number. The line holds the OTP key, and in a line without a serial the first
        # column is the key.
        key = "3132333435363738393031323334353637383930"
        for csv, message in ((f"tok1, {key}, totp, 6, abc\n", "Line 1 contains a value that is not valid."),
                             (f"tok1, {key}, daypassword, 6, soon\n", "Line 1 contains a value that is not valid."),
                             (f"# a comment\ntok1, {key}, hotp, six\n", "Line 2 contains a value that is not valid."),
                             (f"tok1, {key}, hotp, \n", "Line 1 contains a value that is not valid."),
                             (f"{key}, hotp, 6\n", "Unknown token type in line 1."),
                             ("# version: 2\nuser1, resolver1\n", "Line 2 has fewer than four columns: version 2 "
                                                                  "needs the user, the resolver, the realm and the "
                                                                  "serial.")):
            with self.subTest(csv=csv):
                with self.assertRaises(TokenImportException) as context:
                    parseOATHcsv(csv)
                self.assertEqual(message, context.exception.message)

    def test_00_import_oath_repeated_serial(self):
        # A later line with the same serial replaces the earlier line. Only the OTP length of the line that remains
        # is checked, and its line number is in the message.
        key = "3132333435363738393031323334353637383930"
        tokens = parseOATHcsv(f"tok1, {key}, hotp, six\ntok1, {key}, hotp, 8\ntok2, {key}, totp, 6\n")
        self.assertEqual({"tok1": "8", "tok2": "6"}, {serial: params["otplen"] for serial, params in tokens.items()})
        with self.assertRaises(TokenImportException) as context:
            parseOATHcsv(f"tok1, {key}, hotp, 8\ntok2, {key}, totp, 6\ntok1, {key}, hotp, six\n")
        self.assertEqual("Line 3 contains a value that is not valid.", context.exception.message)

    def test_00_import_errors_name_no_imported_value(self):
        # An import error reaches the HTTP response and the audit log. For the files of this test, it names a line, a
        # KeyPackage or the serial of a Key, but no other value of the file, because the value can be a key.
        key = "3132333435363738393031323334353637383930"
        secret_cell = "x" + key
        broken_inputs = {}
        token_classes = {token_class.get_class_type(): token_class for token_class in get_token_classes()}
        self.assertIn("hotp", token_classes)
        for token_type, token_class in sorted(token_classes.items()):
            # The fourth column is the OTP length for the types that keep it in their parameters. The other types
            # read the OCRA suite or the TANs there, take the OTP length from the password, or do not use an OTP
            # length (passkey).
            if "otplen" in token_class.get_import_csv(["tok1", key, token_type, "6"]):
                broken_inputs[f"oath {token_type} column 4"] = (parseOATHcsv,
                                                               f"tok1, {key}, {token_type}, {secret_cell}\n")
            # Only these types have a fifth column: the counter or the time step
            if token_type in ("hotp", "totp", "daypassword"):
                broken_inputs[f"oath {token_type} column 5"] = (parseOATHcsv,
                                                               f"tok1, {key}, {token_type}, 6, {secret_cell}\n")
        # A missing key column moves the key into the type column
        broken_inputs["oath key as type"] = (parseOATHcsv, f"tok1, , {key}\n")
        # A line without a serial has the key in the first column
        broken_inputs["oath line without a serial"] = (parseOATHcsv, f"{key}, hotp, 6\n")
        # A shifted line moves the AES key into the column of the public ID
        broken_inputs["yubico key as public id"] = (
            parseYubicoCSV, f"Yubico OTP,12/11/2013 11:10,1,{key},ab86c04de6a3,{key},,,0,0,0,0\n")
        broken_inputs["yubico static key"] = (parseYubicoCSV, f"508326,,,{secret_cell},,2013-12-12T08:44:34,\n")
        broken_inputs["safenet entity"] = (
            parseSafeNetXML, f'<?xml version="1.0"?><!DOCTYPE Tokens [<!ENTITY x{key} SYSTEM '
                             f'"http://example.com/{key}">]><Tokens>&x{key};</Tokens>')
        broken_inputs["safenet syntax"] = (parseSafeNetXML, f'<Tokens><Token serial="S1"><Seed>{key}</Seed></Tokens>')
        broken_inputs["pskc wrong key"] = (lambda data: parsePSKCdata(data, preshared_key_hex="00" * 16,
                                                                      validate_mac="no_check"), XML_PSKC_AES)
        broken_inputs["pskc iteration count"] = (
            lambda data: parsePSKCdata(data, password="qwerty"),
            XML_PSKC_PASSWORD_PREFIX.replace("<IterationCount>1000<", f"<IterationCount>{secret_cell}<"))
        broken_inputs["pskc tag name"] = (parsePSKCdata, pskc_totp(inside=f"<x:k{key}:y>v</x:k{key}:y>"))
        for name, (parser, data) in broken_inputs.items():
            with self.subTest(name=name):
                with self.assertRaises(TokenImportException) as context:
                    parser(data)
                self.assertNotIn(key, context.exception.message)
                self.assertNotIn("AAECAwQFBgcICQoLDA0OD", context.exception.message)

    def test_00_import_broken_files(self):
        public_id_not_modhex = ("Yubico OTP,12/11/2013 11:10,1,xyzxyzxyzxyz,fcacd6b5d23b,"
                                "c0e7b8c8f1ff31b2d0d4a2e8a0c4f8e1,,,0,0,0,0,0,0,0,0,0,0\n")
        with self.assertRaisesRegex(TokenImportException, "The public ID in line 1 is not modhex."):
            parseYubicoCSV(public_id_not_modhex)

        with self.assertRaisesRegex(TokenImportException, "entity declarations and external references are not "
                                                          "allowed"):
            parseSafeNetXML('<?xml version="1.0"?><!DOCTYPE Tokens [<!ENTITY a "b">]><Tokens>&a;</Tokens>')
        # A DTD without an entity is accepted
        self.assertEqual({}, parseSafeNetXML('<?xml version="1.0"?><!DOCTYPE Tokens []><Tokens></Tokens>'))

        container = ('<?xml version="1.0"?><KeyContainer Version="1.0" xmlns="urn:ietf:params:xml:ns:keyprov:pskc">'
                     '<KeyPackage>{key}</KeyPackage></KeyContainer>')
        for key in ('<Key Id="X1"></Key>',
                    '<Key Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp"></Key>',
                    ''):
            with self.subTest(key=key):
                with self.assertRaisesRegex(TokenImportException,
                                            "The KeyPackage number 1 has no Key with the attributes Algorithm and Id."):
                    parsePSKCdata(container.format(key=key))
        with self.assertRaisesRegex(TokenImportException,
                                    "The Key X1 has no AlgorithmParameters with a ResponseFormat Length."):
            parsePSKCdata(container.format(key='<Key Id="X1" Algorithm="urn:ietf:params:xml:ns:keyprov:pskc:hotp">'
                                               '</Key>'))

    def test_00_import_broken_files_name_the_place(self):
        password_file = XML_PSKC_PASSWORD_PREFIX
        rows = {
            "yubico static key not hex": (parseYubicoCSV, "508326,,,9e2fd386224a7f77e9b5aee77546403x,,2013-12-12,\n",
                                          "The AES key in line 1 is not valid."),
            "yubico static key length": (parseYubicoCSV, "508326,,,9e2fd386,,2013-12-12,\n",
                                         "The AES key in line 1 is not valid."),
            "pskc no key derivation method": (
                parsePSKCdata, pskc_totp(before="<EncryptionKey><DerivedKey></DerivedKey></EncryptionKey>"),
                "The DerivedKey has no KeyDerivationMethod with an Algorithm."),
            "pskc no salt": (parsePSKCdata, password_file.replace("<Salt>", "<NoSalt>").replace("</Salt>", "</NoSalt>"),
                             "The KeyDerivationMethod needs a Salt, a KeyLength and an IterationCount."),
            "pskc iteration count": (parsePSKCdata, password_file.replace("<IterationCount>1000<",
                                                                          "<IterationCount>many<"),
                                     "The Salt, the KeyLength or the IterationCount of the KeyDerivationMethod is "
                                     "not valid."),
            "pskc iteration count zero": (parsePSKCdata, password_file.replace("<IterationCount>1000<",
                                                                               "<IterationCount>0<"),
                                          "The Salt, the KeyLength or the IterationCount of the KeyDerivationMethod "
                                          "is not valid."),
            "pskc tag in a key package": (parsePSKCdata, pskc_totp(inside="<a:b:c>v</a:b:c>"),
                                          "The KeyPackage number 1 contains a tag name with more than one colon."),
            "pskc tag outside a key package": (parsePSKCdata, pskc_totp(before="<a:b:c>v</a:b:c>"),
                                               "The PSKC data contains a tag name with more than one colon."),
        }
        for name, (parser, data, message) in rows.items():
            with self.subTest(name=name):
                with self.assertRaises(TokenImportException) as context:
                    if parser is parsePSKCdata:
                        parser(data, password="qwerty")
                    else:
                        parser(data)
                self.assertEqual(message, context.exception.message)

        # Values that work today give the same result: an empty element gives no value, and the time drift that a
        # TOTP token stores after a resynchronization is a decimal number
        tokens, _ = parsePSKCdata(pskc_totp(length="", counter="", interval="60", drift="-15.0"))
        self.assertEqual({"type": "totp", "otplen": 6, "hashlib": "sha1",
                          "otpkey": "3132333435363738393031323334353637383930", "counter": "", "timeStep": "60",
                          "timeShift": "-15.0"}, tokens["S1"])

    def test_00_import_oath_fourth_column_of_password_and_passkey_tokens(self):
        # A password token takes its OTP length from the password, and a passkey token has none. The fourth column is
        # not read for them, so any value there imports. A HOTP token stores the OTP length.
        key = "3132333435363738393031323334353637383930"
        tokens = parseOATHcsv(f"OK1, {key}, hotp, 6\nPW1, mypassword, pw, \nREG1, regcode, registration, x\n"
                              f"PK1, {key}, passkey, six\n")
        self.assertEqual(["OK1", "PW1", "REG1", "PK1"], list(tokens))
        for serial, params in tokens.items():
            params["user"] = {}
            import_token(serial, params)
        self.assertEqual(6, get_one_token(serial="OK1").token.otplen)
        self.assertEqual(len("mypassword"), get_one_token(serial="PW1").token.otplen)
        for serial in tokens:
            remove_token(serial)
        with self.assertRaises(TokenImportException) as context:
            parseOATHcsv(f"OK1, {key}, hotp, 6\nPW1, {key}, spass, \n")
        self.assertEqual("Line 2 contains a value that is not valid.", context.exception.message)

    def test_00_import_pskc_skips_a_key_with_a_number_that_is_not_valid(self):
        # A HOTP or TOTP Key whose OTP length or counter is not a number is not imported, the other Keys are. A
        # password token takes its OTP length from the password. The time step and the time drift are not checked.
        packages = (pskc_key("GOOD1", "hotp", data="<Counter><PlainValue>3</PlainValue></Counter>")
                    + pskc_key("BADCOUNTER", "hotp", data="<Counter><PlainValue>ten</PlainValue></Counter>")
                    + pskc_key("BADLENGTH", "totp", length="six")
                    + pskc_key("PW1", "pw", length="six")
                    + pskc_key("TOTP1", "totp", data="<TimeInterval><PlainValue>1m</PlainValue></TimeInterval>"
                                                     "<TimeDrift><PlainValue>None</PlainValue></TimeDrift>")
                    + pskc_key("TOTP2", "totp", data="<TimeInterval><PlainValue>30.0</PlainValue></TimeInterval>"))
        tokens, not_imported = parsePSKCdata(PSKC_CONTAINER.format(packages=packages))
        self.assertEqual(["GOOD1", "PW1", "TOTP1", "TOTP2"], list(tokens))
        self.assertEqual(["BADCOUNTER", "BADLENGTH"], not_imported)
        self.assertEqual("3", tokens["GOOD1"]["counter"])
        self.assertEqual(("1m", "None"), (tokens["TOTP1"]["timeStep"], tokens["TOTP1"]["timeShift"]))
        self.assertEqual("30.0", tokens["TOTP2"]["timeStep"])

        # Two Keys of one device can have the same serial. A later Key that is imported replaces the skipped one, as
        # it replaces an earlier Key that is imported, so the serial is not reported as not imported.
        tokens, not_imported = parsePSKCdata(PSKC_CONTAINER.format(
            packages=pskc_key("DUP1", "hotp", data="<Counter><PlainValue>ten</PlainValue></Counter>")
            + pskc_key("DUP1", "hotp", data="<Counter><PlainValue>4</PlainValue></Counter>")))
        self.assertEqual("4", tokens["DUP1"]["counter"])
        self.assertEqual([], not_imported)
        # The last Key with a serial decides also when it is the one that is not imported
        tokens, not_imported = parsePSKCdata(PSKC_CONTAINER.format(
            packages=pskc_key("DUP2", "hotp", data="<Counter><PlainValue>4</PlainValue></Counter>")
            + pskc_key("DUP2", "hotp", data="<Counter><PlainValue>ten</PlainValue></Counter>")))
        self.assertEqual({}, tokens)
        self.assertEqual(["DUP2"], not_imported)

        # With a MAC that is not valid, no Key is imported, and the skipped Key is still named
        xml_wrong_mac = XML_PSKC_AES.replace("Su+NvtQfmvfJzF6bmQiJqoLRExc=", "Su+NvtQfmvfJzF6XYZiJqoLRExc=")
        tokens, not_imported = parsePSKCdata(xml_wrong_mac + pskc_key("BADCOUNTER", "hotp", data="<Counter>"
                                                                      "<PlainValue>ten</PlainValue></Counter>"),
                                             preshared_key_hex="12345678901234567890123456789012")
        self.assertEqual({}, tokens)
        self.assertEqual(["987654321", "BADCOUNTER"], sorted(not_imported))

    def test_01_import_aladdin_xml(self):
        self.assertRaises(TokenImportException, parseSafeNetXML, 'no xml')
        tokens = parseSafeNetXML(ALADDINXML)
        self.assertTrue(len(tokens) == 2)
        self.assertTrue("00040008CFA52" in tokens, tokens)

        # fail to import without toplevel TOKENS tag
        self.assertRaises(TokenImportException, parseSafeNetXML,
                          ALADDINXML_WITHOUT_TOKENS)

    def test_02_import_yubikey(self):
        tokens = parseYubicoCSV(YUBIKEY_CSV)
        self.assertTrue(len(tokens) == 7, len(tokens))
        self.assertTrue("UBAM00508326_1" in tokens, tokens)

        tokens, _ = parsePSKCdata(YUBIKEY_PSKC_TOTP)
        self.assertTrue(len(tokens) == 1, len(tokens))
        self.assertTrue("UBAM10944003_2" in tokens, tokens)
        self.assertEqual(tokens["UBAM10944003_2"]["type"], "yubikey")

        tokens, _ = parsePSKCdata(YUBIKEY_PSKC_HOTP)
        self.assertTrue(len(tokens) == 1, len(tokens))
        self.assertTrue("UBOM10944003_1" in tokens, tokens)
        self.assertEqual(tokens["UBOM10944003_1"]["type"], "hotp")

    def test_03_import_pskc(self):
        self.assertRaises(TokenImportException, parsePSKCdata, 'not xml')

        tokens, _ = parsePSKCdata(XML_PSKC)
        self.assertEqual(len(tokens), 7)
        self.assertEqual(tokens["1000133508267"].get("type"), "hotp")
        self.assertEqual(tokens["1000133508267"].get("hashlib"), "sha256")
        self.assertEqual(tokens["2600135004013"].get("type"), "totp")
        self.assertEqual(tokens["2600135004013"].get("hashlib"), "sha1")

        # Check the TOTP counter...
        self.assertEqual(tokens["2600135004013"].get("counter"), "121212")
        self.assertEqual(tokens["2600135004013"].get("timeShift"), "-122")
        self.assertEqual(tokens["2600135004013"].get("timeStep"), "60")

        # check the PW token
        self.assertEqual(tokens["PW001"].get("type"), "pw")
        self.assertEqual(tokens["PW001"].get("otplen"), "12")

        # The secret (password) of the pw token is "123456789012"
        self.assertEqual(tokens["PW001"].get("otpkey"), hexlify_and_unicode("123456789012"))

    def test_04_import_pskc_aes(self):
        # Test default and all tokens are valid
        encryption_key_hex = "12345678901234567890123456789012"
        tokens, not_imported = parsePSKCdata(XML_PSKC_AES,
                                             preshared_key_hex=encryption_key_hex)
        self.assertEqual(len(tokens), 1)
        self.assertEqual(len(not_imported), 0)
        self.assertEqual(tokens["987654321"].get("type"), "hotp")
        self.assertEqual(tokens["987654321"].get("otplen"), "8")
        self.assertEqual(tokens["987654321"].get("otpkey"),
                         "3132333435363738393031323334353637383930")
        self.assertEqual(tokens["987654321"].get("description"), "Manufacturer")

        # Test 'check_fail_hard' no token parsed
        xml_wrong_mac = XML_PSKC_AES.replace("Su+NvtQfmvfJzF6bmQiJqoLRExc=", "Su+NvtQfmvfJzF6XYZiJqoLRExc=")
        tokens, not_imported = parsePSKCdata(xml_wrong_mac,
                                             preshared_key_hex=encryption_key_hex)
        self.assertEqual(len(tokens), 0)
        self.assertEqual(len(not_imported), 1)

        # Test 'no_check' all tokens parsed and no exception
        xml_wrong_mac = XML_PSKC_AES.replace("Su+NvtQfmvfJzF6bmQiJqoLRExc=", "Su+NvtQfmvfJzF6XYZiJqoLRExc=")
        tokens, not_imported = parsePSKCdata(xml_wrong_mac,
                                             preshared_key_hex=encryption_key_hex, validate_mac='no_check')
        self.assertEqual(len(tokens), 1)
        self.assertEqual(len(not_imported), 0)
        self.assertEqual(tokens["987654321"].get("type"), "hotp")
        self.assertEqual(tokens["987654321"].get("otplen"), "8")
        self.assertEqual(tokens["987654321"].get("otpkey"),
                         "3132333435363738393031323334353637383930")
        self.assertEqual(tokens["987654321"].get("description"), "Manufacturer")

        # Test 'check_fail_soft' no token parsed and no exception
        xml_wrong_mac = XML_PSKC_AES.replace("Su+NvtQfmvfJzF6bmQiJqoLRExc=", "Su+NvtQfmvfJzF6XYZiJqoLRExc=")
        tokens, not_imported = parsePSKCdata(xml_wrong_mac,
                                             preshared_key_hex=encryption_key_hex, validate_mac='check_fail_soft')
        self.assertEqual(len(tokens), 0)
        self.assertEqual(len(not_imported), 1)

    def test_05_import_pskc_password(self):
        password = "qwerty"

        self.assertRaises(TokenImportException, parsePSKCdata,
                          XML_PSKC_PASSWORD_PREFIX)

        tokens, _ = parsePSKCdata(XML_PSKC_PASSWORD_PREFIX, password=password)
        self.assertEqual(len(tokens), 1)
        self.assertEqual(tokens["987654321"].get("type"), "hotp")
        self.assertEqual(tokens["987654321"].get("otplen"), "8")
        self.assertEqual(tokens["987654321"].get("otpkey"),
                         hexlify_and_unicode("12345678901234567890"))
        self.assertEqual(tokens["987654321"].get("description"),
                         "TokenVendorAcme")

    def test_06_export_pskc(self):
        # create three tokens
        t1 = init_token({"serial": "t1", "type": "hotp", "otpkey": "123456",
                         "description": "söme ünicøde"})
        t2 = init_token({"serial": "t2", "type": "totp", "otpkey": "123456",
                         "description": "something <with> xml!"})
        t3 = init_token({"serial": "t3", "type": "spass", "otpkey": "123456"})
        t4 = init_token({"serial": "t4", "type": "pw", "otpkey": "lässig",
                         "description": "password token"})
        tlist = [t1, t2, t3, t4]
        # export the tokens
        psk, token_num, soup = export_pskc(tlist)
        # Only 3 tokens exported, the spass token does not get exported!
        self.assertEqual(token_num, 3)
        self.assertEqual(len(psk), 32)
        export = "{0!s}".format(soup)
        # remote the tokens
        remove_token("t1")
        remove_token("t2")
        remove_token("t3")
        remove_token("t4")
        # import the tokens again
        tokens, _ = parsePSKCdata(export, preshared_key_hex=psk)
        self.assertEqual(len(tokens), 3)
        self.assertEqual(tokens.get("t1").get("type"), "hotp")
        self.assertEqual(tokens.get("t1").get("otpkey"), "123456")
        # unicode gets replaced
        self.assertEqual(tokens.get("t1").get("description"), "s?me ?nic?de")
        self.assertEqual(tokens.get("t2").get("type"), "totp")
        self.assertEqual(tokens.get("t2").get("timeStep"), "30")
        self.assertEqual(tokens.get("t2").get("description"), "something <with> xml!")
        # password token
        self.assertEqual(tokens.get("t4").get("otpkey"), "lässig")


class GPGTestCase(MyTestCase):

    @unittest.skipIf(not gpg_available, "'gpg' binary not available")
    def test_00_gpg_error_names_no_imported_value(self):
        # The message gives the status of the decryption. The output of gpg can repeat a part of the data, for example
        # an armor header that is not valid.
        key = "3132333435363738393031323334353637383930"
        gpg_import = GPGImport({"PI_GNUPG_HOME": "tests/testdata/gpg"})
        for data in (f"tok1, {key}, hotp\n", f"-----BEGIN PGP MESSAGE-----\n\n{key}\n-----END PGP MESSAGE-----\n",
                     f"-----BEGIN PGP MESSAGE-----\nX{key}\n\nabc\n-----END PGP MESSAGE-----\n"):
            with self.subTest(data=data[:40]):
                with self.assertRaises(TokenImportException) as context:
                    gpg_import.decrypt(data)
                self.assertTrue(context.exception.message.startswith("GPG decryption failed: "),
                                context.exception.message)
                self.assertNotIn(key, context.exception.message)

    def test_00_gpg_decrypt_without_the_gpg_folder(self):
        gpg_import = GPGImport({"PI_GNUPG_HOME": "tests/testdata/no-such-gpg-folder"})
        with self.assertRaisesRegex(TokenImportException,
                                    "the GPG folder tests/testdata/no-such-gpg-folder .PI_GNUPG_HOME. does not exist"):
            gpg_import.decrypt("data")

    @unittest.skipIf(not gpg_available, "'gpg' binary not available")
    def test_00_gpg_decrypt(self):
        GPG = GPGImport({"PI_GNUPG_HOME": "tests/testdata/gpg"})
        pubkeys = GPG.get_publickeys()
        self.assertEqual(len(pubkeys), 1)
        self.assertTrue("2F25BAF8645350BB" in pubkeys)

        r = GPG.decrypt(HALLO_PAYLOAD)
        self.assertEqual(r, "Hallo\n")

        self.assertRaises(Exception, GPG.decrypt, WRONG_PAYLOAD)
