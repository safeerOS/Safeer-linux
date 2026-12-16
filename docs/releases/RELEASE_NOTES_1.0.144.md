# Safeer Browser 1.0.144 · Safeer OS 0.4.104 · Safeer Control 2.1.99

## Slovenščina
- **Global Link med središči:** sporočilo naprave, ki je za drugim središčem, prek posredovanja (relay) sprejmemo samo, če ga je podpisalo njeno središče. Sosednje središče ga po tej poti ne more več poslati v imenu naprave drugega središča. Isto pravilo velja v Safeer OS za Android 2.1.245.
- **Odhod naprave iz kroga:** naprava, ki zapusti krog, je odstranjena na vseh središčih. Starejši zapis z drugega središča je ne vrne več v krog in njenega imena ne zaklene.

## English
- **Global Link between hubs:** a message from a device behind another hub is accepted over relay only when its own hub signed it. A neighbouring hub can no longer use this path to send it in the name of another hub's device. The same rule is in Safeer OS for Android 2.1.245.
- **Device leaving the circle:** a device that leaves the circle is removed on every hub. An older record from another hub no longer brings it back or locks its name.
