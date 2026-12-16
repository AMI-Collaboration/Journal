(define (problem securebathroom_robot4)
  (:domain robot4)
  (:objects
    robot4 - robot
    countertop - object
    cabinet - object
    bathroomlocation - object
  )
  (:init
    (at robot4 bathroomlocation)
    (inaction robot4)
  )
  (:goal
    (and
      (at robot4 countertop)
      (at robot4 cabinet)
      (object-close cabinet)
      (secured-items countertop)
    )
  )
)