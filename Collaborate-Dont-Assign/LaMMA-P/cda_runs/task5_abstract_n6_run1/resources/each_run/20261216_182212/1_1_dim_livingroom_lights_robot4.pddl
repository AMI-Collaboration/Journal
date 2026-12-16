(define (problem dim_livingroom_lights_robot4)
  (:domain robot4)
  (:objects
    robot4 - robot
    lightSwitch - object
    livingRoom - object
   )
   
   (:init 
     (at robot4 livingRoom)
     (not (inaction robot4))
     (not (switch-on robot4 lightSwitch))
   )
   
   (:goal 
     (and 
       (switch-off robot4 lightSwitch)
     )
   )
)